"""Stage 8c, report.

Out: out/<campaign>/report.md with the funnel (sourced, scraped, passed filter, scored,
qualified, kept, enriched), enrichments avoided, dropped quotes, needs-review rows, retries,
spend by provider and stage, and cost per qualified company. Every number comes from the
campaign database.

Two cost lines:
- Cost of this build: everything logged, including re-runs made while debugging.
- Estimated cost to repeat this run: for each logged item (one Claude call target, one
  Apify search, one Apollo match), only the spend from the last run that logged it. That
  drops earlier passes (e.g. a classify pass under an older rubric) and keeps retries made
  inside the final run. It is an estimate built from measured per-call costs, on the high
  side when the last run of a stage ran without an optimization added later (prompt caching).
"""

from __future__ import annotations

from sieve.config import Campaign
from sieve.enrich import avoided
from sieve.export import kept_leads, outcome


def build_report(con, campaign: Campaign) -> str:
    q = lambda sql, *a: con.execute(sql, list(a)).fetchone()[0]  # noqa: E731
    t = campaign.score_threshold
    funnel = [
        ("Sourced (Google Maps places)", q("SELECT count(*) FROM places_raw")),
        ("After dedup", q("SELECT count(*) FROM companies")),
        ("With a website", q("SELECT count(*) FROM companies WHERE domain IS NOT NULL")),
        ("Scraped (ok or thin)", q("SELECT count(*) FROM scrapes WHERE status IN ('ok', 'thin')")),
        ("Passed filter", q("SELECT count(*) FROM filter_decisions WHERE decision = 'pass'")),
        ("Scored", q("SELECT count(*) FROM scores")),
        (f"At or above {t}", q("SELECT count(*) FROM scores WHERE score >= ?", t)),
        ("Kept (stage 6)", q("SELECT count(*) FROM cut_list WHERE kept")),
        ("Enriched (Apollo looked)", q("SELECT count(*) FROM contacts")),
        ("Contact found", q("SELECT count(*) FROM contacts WHERE status <> 'no_person'")),
        ("Verified email", q("SELECT count(*) FROM contacts WHERE status = 'verified'")),
    ]
    contacts = con.execute("SELECT status, count(*) FROM contacts GROUP BY 1 ORDER BY 2 DESC").fetchall()
    av = avoided(con)
    bands = con.execute("SELECT band, count(*) FROM scores GROUP BY 1 ORDER BY 2 DESC").fetchall()
    claude = con.execute("SELECT split_part(item, '|', 1), count(*), sum(usd) FROM spend "
                         "WHERE provider = 'anthropic' GROUP BY 1 ORDER BY 3 DESC").fetchall()
    claude_total = sum(r[2] or 0 for r in claude)
    apify = q("SELECT coalesce(sum(usd), 0) FROM spend WHERE provider = 'apify'")
    credits = q("SELECT coalesce(sum(credits), 0) FROM spend WHERE provider = 'apollo'")
    kept = q("SELECT count(*) FROM cut_list WHERE kept")
    verified = q("SELECT count(*) FROM contacts WHERE status = 'verified'")
    dollars = claude_total + apify
    outcomes = [outcome(ld) for ld in kept_leads(con, campaign)]
    title_credits = q("SELECT coalesce(sum(credits), 0) FROM spend WHERE provider = 'apollo' AND item LIKE 'match|%'")
    repeat = dict(con.execute("""
        WITH last AS (SELECT item, arg_max(run_id, logged_at) AS run_id FROM spend GROUP BY item)
        SELECT provider, coalesce(sum(usd), 0) FROM spend JOIN last USING (item, run_id) GROUP BY provider
    """).fetchall())
    repeat_credits = q("SELECT coalesce(sum(m), 0) FROM (SELECT max(credits) AS m FROM spend "
                       "WHERE provider = 'apollo' GROUP BY item)")
    repeat_usd = repeat.get("anthropic", 0.0) + repeat.get("apify", 0.0)
    filt = con.execute("SELECT decision, count(*) FROM filter_decisions GROUP BY 1 ORDER BY 2 DESC").fetchall()
    retry = q("SELECT count(*) FROM filter_decisions WHERE decision = 'retry'")
    empty = q("SELECT count(*) FROM scores WHERE review_reason LIKE '%empty_scrape%'")

    lines = [f"# sieve report: {campaign.name}", "",
             "Every number comes from this campaign's database. The one estimate, the cost to repeat "
             "this run, is built from logged per-call costs (see Cost).", "",
             "## Funnel", "", "| Step | Companies |", "|---|---|"]
    lines += [f"| {name} | {n} |" for name, n in funnel]
    lines += ["", "## Outcomes", "",
              "- Filter: " + ", ".join(f"{n} {d}" for d, n in filt),
              "- Bands: " + ", ".join(f"{n} {b}" for b, n in bands),
              f"- Needs review: {q('SELECT count(*) FROM scores WHERE needs_review')}",
              f"- Empty scrape (no usable site text; scored on reviews and Maps data): {empty}",
              f"- Dropped quotes: {q('SELECT coalesce(sum(dropped_quotes), 0) FROM scores')}",
              f"- Retry (site couldn't be read): {retry}",
              "- Enrichment results: " + (", ".join(f"{n} {s}" for s, n in contacts) or "none yet"),
              "", "## Contacts (kept companies)", "", "| Result | Companies |", "|---|---|",
              f"| Verified email | {outcomes.count('verified email')} |",
              f"| Website email (not verified) | {outcomes.count('website email')} |",
              f"| Phone only | {outcomes.count('phone only')} |",
              f"| Apollo credits: title search | {title_credits:g} |",
              f"| Apollo credits: open search | {credits - title_credits:g} |",
              "", "## Enrichments avoided", "",
              f"- Scored but never enriched: {av['scored_not_enriched']}",
              f"- Sourced but never enriched: {av['sourced_not_enriched']}",
              "", "## Cost", "", "| Item | Value |", "|---|---|",
              f"| Apify | ${apify:.4f} |"]
    lines += [f"| Claude: {stage} ({n} calls) | ${usd:.4f} |" for stage, n, usd in claude]
    lines += [f"| Claude total | ${claude_total:.4f} |", f"| Apollo credits | {credits:g} |",
              f"| Cost per kept company (Apify + Claude, before Apollo credits) | "
              f"{'$%.3f' % (dollars / kept) if kept else 'n/a'} ({kept} kept) |",
              f"| Cost per verified email (Apify + Claude, before Apollo credits) | "
              f"{'$%.3f' % (dollars / verified) if verified else 'n/a'} ({verified} verified) |",
              f"| **Cost of this build** (everything logged, debugging re-runs included) | "
              f"${dollars:.4f} + {credits:g} Apollo credits |",
              f"| **Estimated cost to repeat this run** (last run per item only: Claude "
              f"${repeat.get('anthropic', 0.0):.4f}, Apify ${repeat.get('apify', 0.0):.4f}) | "
              f"${repeat_usd:.4f} + {repeat_credits:g} Apollo credits |", ""]
    return "\n".join(lines)
