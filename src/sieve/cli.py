"""sieve command line.

One command per stage plus `run`, `eval` and `report`. Every command takes --campaign and
--pilot (one town, one search term, about 10 places, about $0.50). Commands that pay for
anything first print every planned paid call with its estimated cost and wait for a yes;
--dry-run stops after the plan, --yes skips the question.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import typer
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

from sieve import db
from sieve.apify import ApifyClient, ApifyError
from sieve.config import ROOT, Campaign, ConfigError, load_campaign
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


@app.command()
def scrape(campaign: str = CAMPAIGN, pilot: bool = PILOT, dry_run: bool = DRY_RUN, yes: bool = YES) -> None:
    """Stage 3: read each website and write a factual summary."""
    _not_built("scrape")


@app.command(name="filter")
def filter_(campaign: str = CAMPAIGN, pilot: bool = PILOT, dry_run: bool = DRY_RUN, yes: bool = YES) -> None:
    """Stage 4: free rules first, then a cheap model for what the rules can't decide."""
    _not_built("filter")


@app.command()
def score(campaign: str = CAMPAIGN, pilot: bool = PILOT, dry_run: bool = DRY_RUN, yes: bool = YES) -> None:
    """Stage 5: classify against the rubric, check every quote, compute the score in code."""
    _not_built("score")


@app.command()
def cut(campaign: str = CAMPAIGN, pilot: bool = PILOT) -> None:
    """Stage 6: keep the top target_count at or above score_threshold."""
    _not_built("cut")


@app.command()
def enrich(campaign: str = CAMPAIGN, pilot: bool = PILOT, dry_run: bool = DRY_RUN, yes: bool = YES) -> None:
    """Stage 7: find one contact and a verified email, for kept companies only."""
    _not_built("enrich")


@app.command()
def export(campaign: str = CAMPAIGN, pilot: bool = PILOT, dry_run: bool = DRY_RUN, yes: bool = YES) -> None:
    """Stage 8: write first lines, the sequencer CSV and the optional Google Sheet."""
    _not_built("export")


@app.command()
def run(campaign: str = CAMPAIGN, pilot: bool = PILOT, dry_run: bool = DRY_RUN, yes: bool = YES) -> None:
    """Run every stage in order, resuming where the last run stopped."""
    _not_built("run")


@app.command(name="eval")
def eval_(
    campaign: str = CAMPAIGN,
    labels: str = typer.Option(..., "--labels", help="CSV of domain,label,note."),
    holdout: bool = typer.Option(False, "--holdout", help="One run, points table frozen."),
) -> None:
    """Compare hand labels to computed bands: accuracy, confusion matrix, every miss."""
    _not_built("eval")


@app.command()
def report(campaign: str = CAMPAIGN) -> None:
    """Write report.md: funnel, enrichments avoided, dropped quotes, cost per qualified."""
    _not_built("report")
