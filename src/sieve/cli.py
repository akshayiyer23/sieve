"""sieve command line.

One command per stage plus `run`, `eval` and `report`. Every command takes --campaign and
--pilot (one town, one search term, about 10 places, about $0.50). Commands that pay for
anything first print every planned paid call with its estimated cost and wait for a yes;
--dry-run stops after the plan, --yes skips the question.
"""

from __future__ import annotations

import asyncio
import os
from collections import Counter
from pathlib import Path

import httpx
import typer
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

from sieve import classify as stage5
from sieve import cut as stage6
from sieve import db, evaluate, site_contacts
from sieve import enrich as stage7
from sieve import export as stage8
from sieve import filter as stage4
from sieve.apify import ApifyClient, ApifyError
from sieve.config import ROOT, Campaign, ConfigError, load_campaign
from sieve.evaluate import blind_sample, write_blind
from sieve.llm import SUMMARY_MAX_TOKENS, AnthropicParser, AnthropicSummarizer, Budget, worst_case
from sieve.personalize import (
    FIRST_LINE_MAX_TOKENS,
    FIRST_LINE_SYSTEM,
    MAX_SAME_FIRST_WORD,
    FirstLine,
    first_line_prompt,
    first_word,
    opener,
    over_first_word_cap,
    write_first_lines,
)
from sieve.report import build_report
from sieve.score import check_signals
from sieve.scrape import (
    SUMMARY_MAX_CHARS,
    Fetcher,
    clear_unusable_summaries,
    no_website_count,
    pending_scrapes,
    pending_summaries,
    scrape_pending,
    summarize_pending,
)
from sieve.source import finish, load_csv, plan_searches, price_calls, run_searches
from sieve.spend import CapExceeded, allocate, print_plan

app = typer.Typer(help="Qualify-first enrichment: score every company before you pay to enrich it.")
console = Console()

CAMPAIGN = typer.Option(..., "--campaign", "-c", help="Campaign name: campaigns/<name>.yaml")
PILOT = typer.Option(False, "--pilot", help="One town, one search term, ~10 places (~$0.50).")
DRY_RUN = typer.Option(False, "--dry-run", help="Print planned paid calls and costs, then stop.")
YES = typer.Option(False, "--yes", "-y", help="Don't ask before paid calls (the plan still prints).")


def _load(name: str, pilot: bool) -> Campaign:
    load_dotenv(ROOT / ".env")
    try:
        campaign = load_campaign(name)
    except ConfigError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(code=2) from e
    if pilot:
        console.print(f"[bold]Pilot mode[/bold]: {campaign.pilot.search_term} in "
                      f"{campaign.pilot.location}, up to {campaign.pilot.max_places} places.")
        campaign = campaign.piloted()
    return campaign


def _not_built(stage: str) -> None:
    typer.echo(f"{stage}: not built yet.")
    raise typer.Exit(code=1)


def _print_counts(counts: dict, spent: float, est: float | None) -> None:
    table = Table(title="Source funnel")
    table.add_column("Step")
    table.add_column("Count", justify="right")
    for key in ("raw_places", "companies_after_dedup", "merged_away", "with_domain",
                "job_posts", "companies_hiring", "errors"):
        if key in counts:
            table.add_row(key.replace("_", " "), str(counts[key]))
    console.print(table)
    est_text = f" (estimated ${est:.2f})" if est is not None else ""
    console.print(f"Apify spent: [bold]${spent:.4f}[/bold]{est_text}")


def _claude_left(con, campaign: Campaign) -> float:
    """The Claude cap covers the whole campaign database, not one command: what scrape, filter
    and score already spent is subtracted, so the stages together stay under it."""
    spent = con.execute("SELECT coalesce(sum(usd), 0) FROM spend WHERE provider = 'anthropic'").fetchone()[0]
    left = max(0.0, campaign.limits.max_llm_usd_per_run - spent)
    console.print(f"Claude cap ${campaign.limits.max_llm_usd_per_run:.2f}: ${spent:.4f} already spent "
                  f"in this campaign, ${left:.4f} left.")
    return left


def _spent(con, run_id: str) -> float:
    return con.execute("SELECT coalesce(sum(usd), 0) FROM spend WHERE run_id = ?", [run_id]).fetchone()[0]


async def _source_paid(
    campaign: Campaign, con, pilot: bool, dry_run: bool, yes: bool
) -> None:
    token = os.environ.get("APIFY_TOKEN") or None
    if not token and not dry_run:
        console.print("[red]APIFY_TOKEN is not set in .env.[/red]")
        raise typer.Exit(code=2)
    client = ApifyClient(token)
    try:
        calls, skipped = plan_searches(campaign, db.finished_searches(con))
        if not calls:
            console.print(f"All {skipped} searches already finished; rebuilding companies only.")
            run_id = db.start_run(con, "source", campaign.name, pilot, 0.0)
            _print_counts(finish(con, run_id, 0.0, []), 0.0, None)
            return
        try:
            tier = await price_calls(client, calls)
        except (ApifyError, KeyError) as e:
            console.print(f"[red]Could not price the plan: {e}[/red]")
            raise typer.Exit(code=1) from e
        if not token:
            console.print("No APIFY_TOKEN: pricing at the FREE tier (the highest).")
        budget = campaign.limits.max_apify_usd_per_run
        est = sum(c.est_usd for c in calls)
        try:
            allocate(calls, budget)
        except CapExceeded as e:
            print_plan(calls, budget, tier, skipped, console)
            console.print(f"[red]Refusing to run: {e}[/red]")
            raise typer.Exit(code=1) from e
        print_plan(calls, budget, tier, skipped, console)
        if dry_run:
            console.print("Dry run: nothing was called.")
            return
        if not yes and not typer.confirm(f"Run {len(calls)} paid call(s), up to ${budget:.2f}?"):
            console.print("Stopped. Nothing was called.")
            raise typer.Exit(code=1)

        run_id = db.start_run(con, "source", campaign.name, pilot, est)
        try:
            spent, errors = await run_searches(con, client, run_id, calls)
            counts = finish(con, run_id, spent, errors)
        except BaseException as e:
            db.finish_run(con, run_id, "failed", {}, _spent(con, run_id), repr(e))
            raise
        _print_counts(counts, spent, est)
        for err in errors:
            console.print(f"[red]{err}[/red]")
        if errors:
            raise typer.Exit(code=1)
    finally:
        await client.aclose()


@app.command()
def source(
    campaign: str = CAMPAIGN,
    pilot: bool = PILOT,
    dry_run: bool = DRY_RUN,
    yes: bool = YES,
    from_csv: Path = typer.Option(None, "--from-csv", help="Load companies from a CSV instead."),
) -> None:
    """Stages 1-2: pull every company in the target area, tag job posts, then dedup."""
    cfg = _load(campaign, pilot)
    con = db.connect(db.db_path(cfg.name, pilot))
    try:
        if from_csv:
            run_id = db.start_run(con, "source", cfg.name, pilot, 0.0)
            n = load_csv(con, from_csv)
            _print_counts(finish(con, run_id, 0.0, [], {"csv_rows": n}), 0.0, None)
            return
        asyncio.run(_source_paid(cfg, con, pilot, dry_run, yes))
    finally:
        con.close()


async def _scrape(campaign: Campaign, con, pilot: bool, dry_run: bool, yes: bool) -> None:
    if not con.execute("SELECT count(*) FROM companies").fetchone()[0]:
        console.print("[red]No companies yet. Run `sieve source` first.[/red]")
        raise typer.Exit(code=1)
    to_fetch = pending_scrapes(con)
    n_summaries = len(to_fetch) + len(pending_summaries(con))  # every site read may get one
    model = campaign.models.summary
    cap = _claude_left(con, campaign)
    per_call = worst_case(model, SUMMARY_MAX_CHARS + 2_000, SUMMARY_MAX_TOKENS)
    est = n_summaries * per_call
    done_before = con.execute("SELECT count(*) FROM scrapes WHERE status <> 'failed'").fetchone()[0]

    table = Table(title="Planned calls")
    table.add_column("Step")
    table.add_column("Calls")
    table.add_column("Est. $ (upper bound)", justify="right")
    table.add_row("Read websites", f"{len(to_fetch)} sites, homepage + up to "
                  f"{campaign.scrape.max_pages - 1} pages each", "free")
    table.add_row("Summaries", f"{n_summaries} x {model}, up to {SUMMARY_MAX_CHARS:,} chars in, "
                  f"{SUMMARY_MAX_TOKENS} tokens out", f"{est:.4f}")
    console.print(table)
    console.print(f"[bold]Estimated Claude total: at most ${est:.4f}[/bold] of the ${cap:.2f} left under the Claude cap.")
    console.print(f"Skipping {done_before} site(s) already read and {no_website_count(con)} "
                  "company(ies) with no website.")
    if est > cap:
        console.print("[yellow]The upper bound is over what's left of the Claude cap. Every call is "
                      "checked before it starts, so the run stops before the cap; anything left "
                      "is picked up by the next run.[/yellow]")
    if dry_run:
        console.print("Dry run: nothing was called.")
        return
    if not to_fetch and not n_summaries:
        console.print("Nothing to do.")
        return
    key = os.environ.get("ANTHROPIC_API_KEY") or None
    if n_summaries and key and not yes and not typer.confirm(
        f"Make up to {n_summaries} Claude call(s), at most ${est:.4f}?"
    ):
        console.print("Stopped. Nothing was called.")
        raise typer.Exit(code=1)

    run_id = db.start_run(con, "scrape", campaign.name, pilot, est)
    budget = Budget(cap)
    summarizer = None
    try:
        async with httpx.AsyncClient() as http:
            counts = await scrape_pending(con, Fetcher(http, campaign.scrape.timeout_s),
                                          campaign.scrape, campaign.filter)
        errors: list[str] = []
        done = 0
        if key:
            summarizer = AnthropicSummarizer(model, key)
            done, errors = await summarize_pending(con, run_id, summarizer, model, budget,
                                                   SUMMARY_MAX_TOKENS)
        elif pending_summaries(con):
            console.print("[yellow]ANTHROPIC_API_KEY is not set in .env: summaries skipped. "
                          "Re-run to write them; sites already read are not fetched again.[/yellow]")
        counts.update(summaries=done, errors=len(errors))
        db.finish_run(con, run_id, "partial" if errors else "success", counts, budget.spent_usd,
                      "\n".join(errors) or None)
    except BaseException as e:
        db.finish_run(con, run_id, "failed", {}, budget.spent_usd, repr(e))
        raise
    finally:
        if summarizer:
            await summarizer.aclose()

    result = Table(title="Scrape")
    result.add_column("Step")
    result.add_column("Count", justify="right")
    for k in ("ok", "thin", "blocked", "failed", "summaries", "errors"):
        result.add_row(k, str(counts.get(k, 0)))
    console.print(result)
    console.print(f"Claude spent: [bold]${budget.spent_usd:.4f}[/bold] (upper bound ${est:.4f})")
    for err in errors:
        console.print(f"[red]{err}[/red]")


@app.command()
def scrape(campaign: str = CAMPAIGN, pilot: bool = PILOT, dry_run: bool = DRY_RUN, yes: bool = YES) -> None:
    """Stage 3: read each website, extract regex facts, and write a factual summary."""
    cfg = _load(campaign, pilot)
    con = db.connect(db.db_path(cfg.name, pilot))
    try:
        asyncio.run(_scrape(cfg, con, pilot, dry_run, yes))
    finally:
        con.close()


async def _filter(campaign: Campaign, con, pilot: bool, dry_run: bool, yes: bool, show: bool) -> None:
    if not con.execute("SELECT count(*) FROM companies").fetchone()[0]:
        console.print("[red]No companies yet. Run `sieve source` first.[/red]")
        raise typer.Exit(code=1)
    ruled, todo, reused = stage4.plan(con, campaign)
    model = campaign.models.filter
    cap = _claude_left(con, campaign)
    est = sum(worst_case(model, len(stage4.FILTER_SYSTEM) + len(stage4.filter_prompt(co, campaign, q)),
                         stage4.FILTER_MAX_TOKENS) for co, q in todo)

    table = Table(title="Planned calls")
    table.add_column("Step")
    table.add_column("Calls")
    table.add_column("Est. $ (upper bound)", justify="right")
    table.add_row("Free rules", f"{len(ruled) + len(todo) + len(reused)} companies", "free")
    table.add_row("Model", f"{len(todo)} x {model} ({len(reused)} earlier decisions reused)", f"{est:.4f}")
    console.print(table)
    console.print(f"[bold]Estimated Claude total: at most ${est:.4f}[/bold] of the ${cap:.2f} left under the Claude cap.")
    if est > cap:
        console.print("[yellow]The upper bound is over what's left of the Claude cap. Every call is "
                      "checked before it starts, so the run stops before the cap; anything left "
                      "is picked up by the next run.[/yellow]")
    if dry_run:
        console.print("Dry run: nothing was called.")
        return
    key = os.environ.get("ANTHROPIC_API_KEY") or None
    if todo and key and not yes and not typer.confirm(
        f"Make up to {len(todo)} Claude call(s), at most ${est:.4f}?"
    ):
        console.print("Stopped. Nothing was called.")
        raise typer.Exit(code=1)

    run_id = db.start_run(con, "filter", campaign.name, pilot, est)
    budget = Budget(cap)
    judge = None
    errors: list[str] = []
    try:
        if todo and key:
            judge = AnthropicParser(model, key, stage4.Verdict, stage4.FILTER_MAX_TOKENS,
                                    thinking={"type": "disabled"})
            decided, errors = await stage4.decide_with_model(con, run_id, todo, campaign, judge, budget)
        else:
            decided = [stage4.Decision(co.company_id, stage4.RETRY, "model", "model_unavailable",
                                       f"{q}; needs the model, and ANTHROPIC_API_KEY is not set")
                       for co, q in todo]
        decisions = ruled + reused + decided
        stage4.store(con, run_id, decisions)
        counts = stage4.counts(decisions, budget.spent_usd)
        db.finish_run(con, run_id, "partial" if errors else "success", counts, budget.spent_usd,
                      "\n".join(errors) or None)
    except BaseException as e:
        db.finish_run(con, run_id, "failed", {}, budget.spent_usd, repr(e))
        raise
    finally:
        if judge:
            await judge.aclose()

    if show:
        names = dict(con.execute("SELECT company_id, name FROM companies").fetchall())
        detail = Table(title="Decisions")
        for col in ("Company", "Decision", "Stage", "Reason"):
            detail.add_column(col)
        order = {stage4.PASS: 0, stage4.RETRY: 1, stage4.REJECTED: 2}
        for d in sorted(decisions, key=lambda d: (order[d.decision], names[d.company_id])):
            detail.add_row(names[d.company_id], d.decision, d.stage, d.reason)
        console.print(detail)
    result = Table(title="Filter")
    result.add_column("Step")
    result.add_column("Count", justify="right")
    for k in ("companies", "decided_by_rules", "decided_by_model", "pass", "rejected", "retry"):
        result.add_row(k.replace("_", " "), str(counts[k]))
    console.print(result)
    cats = stage4.rejected_categories(con)
    if cats:
        cat_table = Table(title="Rejected categories (check for real ones missing from the allowlist)")
        cat_table.add_column("Google Maps category")
        cat_table.add_column("Companies", justify="right")
        cat_table.add_column("Rejected for category only", justify="right")
        for name, n, only in cats:
            cat_table.add_row(name, str(n), str(only))
        console.print(cat_table)
    console.print(f"Claude spent: [bold]${budget.spent_usd:.4f}[/bold] (upper bound ${est:.4f})")
    for err in errors:
        console.print(f"[red]{err}[/red]")


@app.command(name="filter")
def filter_(
    campaign: str = CAMPAIGN,
    pilot: bool = PILOT,
    dry_run: bool = DRY_RUN,
    yes: bool = YES,
    show: bool = typer.Option(False, "--show", help="Print every company's decision and reason."),
) -> None:
    """Stage 4: free rules first, then a cheap model for what the rules can't decide."""
    cfg = _load(campaign, pilot)
    con = db.connect(db.db_path(cfg.name, pilot))
    try:
        asyncio.run(_filter(cfg, con, pilot, dry_run, yes, show))
    finally:
        con.close()


async def _score(campaign: Campaign, con, pilot: bool, dry_run: bool, yes: bool, show: bool) -> None:
    if not con.execute("SELECT count(*) FROM filter_decisions").fetchone()[0]:
        console.print("[red]No filter decisions yet. Run `sieve filter` first.[/red]")
        raise typer.Exit(code=1)
    try:
        questions = stage5.rubric_questions(campaign.rubric_text)
        check_signals(campaign, questions)
    except ValueError as e:
        console.print(f"[red]{campaign.name}: {e}[/red]")
        raise typer.Exit(code=2) from e
    redo = clear_unusable_summaries(con)
    if redo:
        console.print(f"{len(redo)} company(ies) had an empty scrape or a refused summary; their "
                      "classification was made with that context and will be redone without it.")
    todo = stage5.pending_classifications(con, campaign.rubric_text)
    stale = stage5.stale_classifications(con, campaign.rubric_text)
    model = campaign.models.classify
    cap = _claude_left(con, campaign)
    system = stage5.CLASSIFY_PREAMBLE + campaign.rubric_text
    est = sum(worst_case(model, len(system) + len(stage5.classify_prompt(stage5.load_evidence(con, cid),
                                                                     campaign.scrape.page_hints)),
                         stage5.CLASSIFY_MAX_TOKENS) for cid in todo)
    done_before = con.execute("SELECT count(*) FROM classifications").fetchone()[0]

    table = Table(title="Planned calls")
    table.add_column("Step")
    table.add_column("Calls")
    table.add_column("Est. $ (upper bound)", justify="right")
    table.add_row("Classify", f"{len(todo)} x {model}, {len(questions)} questions each, up to "
                  f"{stage5.CLASSIFY_MAX_TOKENS:,} tokens out", f"{est:.4f}")
    table.add_row("Quote check + score", "every classified company, in code", "free")
    console.print(table)
    console.print(f"[bold]Estimated Claude total: at most ${est:.4f}[/bold] of the ${cap:.2f} left under the Claude cap.")
    console.print(f"Skipping {done_before - stale} company(ies) already classified."
                  + (f" {stale} classified under an older rubric will be classified again." if stale else ""))
    if est > cap:
        console.print("[yellow]The upper bound is over what's left of the Claude cap. Every call is "
                      "checked before it starts, so the run stops before the cap; anything left "
                      "is picked up by the next run.[/yellow]")
    if dry_run:
        console.print("Dry run: nothing was called.")
        return
    key = os.environ.get("ANTHROPIC_API_KEY") or None
    if todo and not key:
        console.print("[yellow]ANTHROPIC_API_KEY is not set in .env: nothing classified; "
                      "scoring what is already classified.[/yellow]")
    if todo and key and not yes and not typer.confirm(
        f"Make up to {len(todo)} Claude call(s), at most ${est:.4f}?"
    ):
        console.print("Stopped. Nothing was called.")
        raise typer.Exit(code=1)

    run_id = db.start_run(con, "score", campaign.name, pilot, est)
    budget = Budget(cap)
    judge = None
    errors: list[str] = []
    done = 0
    try:
        if todo and key:
            judge = AnthropicParser(model, key, stage5.answer_schema(questions), stage5.CLASSIFY_MAX_TOKENS,
                                    effort=stage5.CLASSIFY_EFFORT, cache_system=True)
            done, errors = await stage5.classify_pending(con, run_id, todo, campaign, judge, budget)
        counts = {"classified": done, **stage5.score_all(con, campaign), "errors": len(errors)}
        db.finish_run(con, run_id, "partial" if errors else "success", counts, budget.spent_usd,
                      "\n".join(errors) or None)
    except BaseException as e:
        db.finish_run(con, run_id, "failed", {}, budget.spent_usd, repr(e))
        raise
    finally:
        if judge:
            await judge.aclose()

    if show:
        rows = con.execute("""
            SELECT c.name, s.score, s.band, s.confidence, s.needs_review, s.dropped_quotes, s.score_breakdown
            FROM scores s JOIN companies c USING (company_id) ORDER BY s.score DESC, c.name
        """).fetchall()
        detail = Table(title="Scores")
        for col in ("Company", "Score", "Band", "Confidence", "Review", "Dropped", "Breakdown"):
            detail.add_column(col)
        for name, sc, band, conf, review, dropped, breakdown in rows:
            detail.add_row(name, str(sc), band, conf, "yes" if review else "", str(dropped), breakdown)
        console.print(detail)
    result = Table(title="Score")
    result.add_column("Step")
    result.add_column("Count", justify="right")
    for k in ("classified", "scored", "great", "okay", "bad", "disqualified", "needs_review", "empty_scrape",
              "dropped_quotes", "errors"):
        result.add_row(k.replace("_", " "), str(counts[k]))
    console.print(result)
    console.print(f"Claude spent: [bold]${budget.spent_usd:.4f}[/bold] (upper bound ${est:.4f})")
    for err in errors:
        console.print(f"[red]{err}[/red]")


@app.command()
def score(
    campaign: str = CAMPAIGN,
    pilot: bool = PILOT,
    dry_run: bool = DRY_RUN,
    yes: bool = YES,
    show: bool = typer.Option(False, "--show", help="Print every company's score and breakdown."),
) -> None:
    """Stage 5: classify against the rubric, check every quote, compute the score in code."""
    cfg = _load(campaign, pilot)
    con = db.connect(db.db_path(cfg.name, pilot))
    try:
        asyncio.run(_score(cfg, con, pilot, dry_run, yes, show))
    finally:
        con.close()


@app.command()
def cut(campaign: str = CAMPAIGN, pilot: bool = PILOT) -> None:
    """Stage 6: keep the top target_count at or above score_threshold."""
    cfg = _load(campaign, pilot)
    con = db.connect(db.db_path(cfg.name, pilot))
    try:
        run_id = db.start_run(con, "cut", cfg.name, pilot, 0.0)
        counts = stage6.cut(con, cfg)
        db.finish_run(con, run_id, "success", counts, 0.0)
        console.print(f"Scored {counts['scored']}; {counts['at_threshold']} at or above {cfg.score_threshold}; "
                      f"[bold]kept {counts['kept']}[/bold] (target_count {cfg.target_count}).")
    finally:
        con.close()


async def _enrich(campaign: Campaign, con, pilot: bool, dry_run: bool, yes: bool) -> None:
    todo = stage7.pending(con)
    kept = len(stage6.kept_ids(con))
    if not kept:
        console.print("[red]Nothing kept yet. Run `sieve cut` first.[/red]")
        raise typer.Exit(code=1)
    cap = campaign.limits.max_apollo_credits_per_run
    spent = stage7.credits_spent(con)
    table = Table(title="Planned Apollo calls")
    table.add_column("Step")
    table.add_column("Calls")
    table.add_column("Credits (upper bound)", justify="right")
    table.add_row("People search (by domain, titles)", f"{len(todo)}", "0")
    table.add_row("People match (1 person per company)", f"up to {len(todo)}", f"{len(todo)}")
    console.print(table)
    console.print(f"[bold]At most {len(todo)} credits[/bold]; cap {cap}, {spent:g} already spent, "
                  f"{kept - len(todo)} kept companies already enriched. Credits are charged only when "
                  "Apollo returns data; cached responses cost nothing.")
    if spent + len(todo) > cap:
        console.print("[yellow]The upper bound is over the cap; the run stops before it.[/yellow]")
    if dry_run:
        console.print("Dry run: nothing was called.")
        return
    key = os.environ.get("APOLLO_API_KEY") or None
    if not key:
        console.print("[red]APOLLO_API_KEY is not set in .env.[/red]")
        raise typer.Exit(code=2)
    if todo and not yes and not typer.confirm(f"Enrich {len(todo)} kept companies, at most {len(todo)} credits?"):
        console.print("Stopped. Nothing was called.")
        raise typer.Exit(code=1)
    run_id = db.start_run(con, "enrich", campaign.name, pilot, 0.0)
    try:
        async with httpx.AsyncClient() as http:
            counts, errors = await stage7.enrich_pending(con, run_id, stage7.ApolloClient(http, key), campaign, cap)
        counts.update(stage7.avoided(con))
        db.finish_run(con, run_id, "partial" if errors else "success", counts, 0.0, "\n".join(errors) or None)
    except BaseException as e:
        db.finish_run(con, run_id, "failed", {}, 0.0, repr(e))
        raise
    result = Table(title="Enrich")
    result.add_column("Step")
    result.add_column("Count", justify="right")
    for k in ("enriched", "verified", "unverified_email", "no_email", "no_person", "credits",
              "scored_not_enriched", "sourced_not_enriched"):
        result.add_row(k.replace("_", " "), f"{counts[k]:g}" if isinstance(counts[k], float) else str(counts[k]))
    console.print(result)
    for err in errors:
        console.print(f"[red]{err}[/red]")


async def _fallback(campaign: Campaign, con, pilot: bool, dry_run: bool, yes: bool) -> None:
    """Free website lookup first, then an open Apollo search for companies still without a person."""
    site = site_contacts.look_up_pending(con)
    console.print(f"Website lookup (free): {site['looked_up']} companies read again from stored pages; "
                  f"{site['with_email']} with a public email, {site['with_name']} with an owner or founder name.")
    todo = stage7.fallback_pending(con)
    max_credits = campaign.enrich.fallback_max_credits
    spent = stage7.fallback_credits(con)
    table = Table(title="Planned Apollo calls (open search)")
    table.add_column("Step")
    table.add_column("Calls")
    table.add_column("Credits (upper bound)", justify="right")
    table.add_row("People search (by domain only)", f"{len(todo)}", "0")
    upper = min(len(todo), max(0, int(max_credits - spent)))
    table.add_row(f"People match (title has: {', '.join(campaign.enrich.fallback_titles)})", f"up to {upper}",
                  f"{upper}")
    console.print(table)
    console.print(f"[bold]At most {upper} credits[/bold]; fallback cap {max_credits}, {spent:g} already spent.")
    if dry_run or not todo:
        console.print("Dry run: Apollo was not called." if dry_run else "Nothing left for the open search.")
        return
    key = os.environ.get("APOLLO_API_KEY") or None
    if not key:
        console.print("[red]APOLLO_API_KEY is not set in .env.[/red]")
        raise typer.Exit(code=2)
    if not yes and not typer.confirm(f"Search {len(todo)} domains, at most {upper} credits?"):
        console.print("Stopped. Apollo was not called.")
        raise typer.Exit(code=1)
    run_id = db.start_run(con, "enrich_fallback", campaign.name, pilot, 0.0)
    try:
        async with httpx.AsyncClient() as http:
            counts, errors = await stage7.fallback_pending_run(con, run_id, stage7.ApolloClient(http, key), campaign,
                                                               campaign.limits.max_apollo_credits_per_run)
        db.finish_run(con, run_id, "partial" if errors else "success", counts, 0.0, "\n".join(errors) or None)
    except BaseException as e:
        db.finish_run(con, run_id, "failed", {}, 0.0, repr(e))
        raise
    result = Table(title="Open search")
    result.add_column("Step")
    result.add_column("Count", justify="right")
    for k, v in counts.items():
        result.add_row(k.replace("_", " "), f"{v:g}" if isinstance(v, float) else str(v))
    console.print(result)
    for err in errors:
        console.print(f"[red]{err}[/red]")


@app.command()
def enrich(
    campaign: str = CAMPAIGN,
    pilot: bool = PILOT,
    dry_run: bool = DRY_RUN,
    yes: bool = YES,
    fallback: bool = typer.Option(False, "--fallback", help="Website lookup (free), then an open Apollo search "
                                                            "for kept companies the title search missed."),
) -> None:
    """Stage 7: find one contact and an email, for kept companies only."""
    cfg = _load(campaign, pilot)
    con = db.connect(db.db_path(cfg.name, pilot))
    try:
        asyncio.run((_fallback if fallback else _enrich)(cfg, con, pilot, dry_run, yes))
    finally:
        con.close()


async def _export(campaign: Campaign, con, pilot: bool, dry_run: bool, yes: bool, rewrite: str | None) -> None:
    leads = stage8.kept_leads(con, campaign)
    if not leads:
        console.print("[red]Nothing kept yet. Run `sieve cut` first.[/red]")
        raise typer.Exit(code=1)
    redo = {ld.company_id for ld in leads if rewrite and ld.signal and ld.signal.name == rewrite}
    crowded = set(over_first_word_cap([(ld.company_id, ld.first_line) for ld in leads
                                       if ld.first_line and ld.company_id not in redo]))
    redo |= crowded
    done = {r[0] for r in con.execute("SELECT company_id FROM first_lines WHERE line <> ''").fetchall()} - redo
    todo = [(ld.company_id, ld.name, ld.city, ld.signal, ld.summary or "")
            for ld in leads if ld.signal and ld.company_id not in done]
    openers = {opener(ld.first_line) for ld in leads if ld.first_line and ld.company_id in done}
    first_words = Counter(first_word(ld.first_line) for ld in leads if ld.first_line and ld.company_id in done)
    model = campaign.models.personalize
    cap = _claude_left(con, campaign)
    est = sum(3 * worst_case(model, len(FIRST_LINE_SYSTEM) + len(first_line_prompt(n, c, sig, details=d)) + 400,
                             FIRST_LINE_MAX_TOKENS)
              for _, n, c, sig, d in todo)
    console.print(f"First lines: {len(todo)} x {model} (up to 3 tries each), at most ${est:.4f}; "
                  f"{len(done)} already written" + (f", {len(redo)} rewritten" if redo else "") +
                  (f" ({len(crowded)} past the cap of {MAX_SAME_FIRST_WORD} lines per first word)" if crowded else "")
                  + ".")
    if dry_run:
        console.print("Dry run: nothing was called.")
        return
    key = os.environ.get("ANTHROPIC_API_KEY") or None
    errors: list[str] = []
    if todo and key:
        if not yes and not typer.confirm(f"Write {len(todo)} first lines, at most ${est:.4f}?"):
            raise typer.Exit(code=1)
        run_id = db.start_run(con, "export", campaign.name, pilot, est)
        budget = Budget(cap)
        writer = AnthropicParser(model, key, FirstLine, FIRST_LINE_MAX_TOKENS, thinking={"type": "disabled"})
        try:
            written, errors = await write_first_lines(con, run_id, todo, model, writer, budget, openers=openers,
                                                       first_words=first_words)
            db.finish_run(con, run_id, "partial" if errors else "success", {"first_lines": written},
                          budget.spent_usd, "\n".join(errors) or None)
        finally:
            await writer.aclose()
        console.print(f"Claude spent: ${budget.spent_usd:.4f}")
    elif todo:
        console.print("[yellow]ANTHROPIC_API_KEY is not set: first lines left empty.[/yellow]")
    out_dir = ROOT / campaign.output.dir
    stage8.write_leads(stage8.kept_leads(con, campaign), out_dir / "leads.csv")
    (out_dir / "report.md").write_text(build_report(con, campaign))
    console.print(f"Wrote {(out_dir / 'leads.csv').relative_to(ROOT)} and {(out_dir / 'report.md').relative_to(ROOT)}.")
    for err in errors:
        console.print(f"[red]{err}[/red]")


@app.command()
def export(
    campaign: str = CAMPAIGN,
    pilot: bool = PILOT,
    dry_run: bool = DRY_RUN,
    yes: bool = YES,
    rewrite: str = typer.Option(None, "--rewrite", help="Write the first lines for this signal again, "
                                                        "e.g. missed_call_reviews."),
) -> None:
    """Stage 8: write first lines, leads.csv and report.md for the kept companies."""
    cfg = _load(campaign, pilot)
    con = db.connect(db.db_path(cfg.name, pilot))
    try:
        asyncio.run(_export(cfg, con, pilot, dry_run, yes, rewrite))
    finally:
        con.close()


@app.command()
def run(campaign: str = CAMPAIGN, pilot: bool = PILOT, dry_run: bool = DRY_RUN, yes: bool = YES) -> None:
    """Run every stage in order, resuming where the last run stopped."""
    _not_built("run")


@app.command()
def labels(
    campaign: str = CAMPAIGN,
    pilot: bool = PILOT,
    n: int = typer.Option(50, "--n", help="How many companies to put in the sheet."),
) -> None:
    """Write out/<campaign>/labels_blind.csv: scored companies to label by hand, no scores shown."""
    cfg = _load(campaign, pilot)
    con = db.connect(db.db_path(cfg.name, pilot))
    try:
        rows = blind_sample(con, n)
    finally:
        con.close()
    if not rows:
        console.print("[red]No scored companies yet. Run `sieve score` first.[/red]")
        raise typer.Exit(code=1)
    path = ROOT / cfg.output.dir / "labels_blind.csv"
    write_blind(rows, path)
    console.print(f"Wrote {len(rows)} companies to {path.relative_to(ROOT)}. Label each great / okay / bad "
                  "from the rubric before looking at any scores.")


@app.command(name="eval")
def eval_(
    campaign: str = CAMPAIGN,
    labels: str = typer.Option(..., "--labels", help="CSV of domain,label,note."),
    holdout: bool = typer.Option(False, "--holdout", help="One run, points table frozen."),
) -> None:
    """Compare hand labels to computed bands: accuracy, confusion matrix, every miss."""
    cfg = _load(campaign, False)
    path = Path(labels) if Path(labels).is_absolute() else ROOT / labels
    try:
        labeled = evaluate.read_labels(path)
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(code=1) from None
    con = db.connect(db.db_path(cfg.name, False))
    try:
        rows, missing = evaluate.compare(con, labeled)
        acc = evaluate.accuracy(rows)
        try:
            evaluate.record_run(con, evaluate.file_sha(path), evaluate.points_sha(cfg.points), holdout,
                                len(rows), acc)
        except ValueError as e:
            console.print(f"[red]{e}[/red]")
            raise typer.Exit(code=1) from None
    finally:
        con.close()
    scored = [r for r in rows if r.predicted]
    console.print(f"{len(labeled)} labels, {len(scored)} matched to a scored company"
                  + (f", {len(missing)} not found" if missing else "") + (" (holdout)" if holdout else ""))
    if acc is not None:
        console.print(f"Accuracy: {sum(r.label == r.predicted for r in scored)}/{len(scored)} = {acc:.0%}")
    m = evaluate.confusion(rows)
    t = Table(title="Your label (rows) vs sieve band (columns)")
    t.add_column("label")
    for b in evaluate.LABELS:
        t.add_column(b, justify="right")
    for a in evaluate.LABELS:
        t.add_row(a, *(str(m[a][b]) for b in evaluate.LABELS))
    console.print(t)
    t = Table(title="Kept by the cut, by your label")
    t.add_column("label")
    t.add_column("labeled", justify="right")
    t.add_column("kept", justify="right")
    for a in evaluate.LABELS:
        t.add_row(a, str(sum(r.label == a for r in scored)), str(sum(r.label == a and r.kept for r in scored)))
    console.print(t)
    misses = sorted((r for r in scored if r.label != r.predicted),
                    key=lambda r: (not (r.label == "bad" and r.kept), -(r.score or 0)))
    for r in misses:
        flag = " [bold red]KEPT[/bold red]" if r.kept else ""
        console.print(f"\n[bold]{r.name}[/bold]: you {r.label}, sieve {r.band} ({r.score}){flag}, "
                      f"confidence {r.confidence}" + (", needs review" if r.needs_review else ""))
        console.print(f"  {r.breakdown}")
    for lb in missing:
        console.print(f"[yellow]Not found: {lb['name'] or lb['domain']}[/yellow]")


@app.command()
def report(campaign: str = CAMPAIGN, pilot: bool = PILOT) -> None:
    """Write report.md: funnel, enrichments avoided, dropped quotes, cost per qualified."""
    cfg = _load(campaign, pilot)
    con = db.connect(db.db_path(cfg.name, pilot))
    try:
        path = ROOT / cfg.output.dir / "report.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(build_report(con, cfg))
        console.print(f"Wrote {path.relative_to(ROOT)}.")
    finally:
        con.close()
