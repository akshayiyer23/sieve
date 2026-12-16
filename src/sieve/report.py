"""Stage 8c, report.

Out: out/<campaign>/report.md with the funnel (sourced, scraped, passed filter, scored,
qualified, kept, enriched), enrichments avoided, dropped quotes, needs-review rows, retries,
spend by provider and stage, and cost per qualified company. Every number comes from the
campaign database.
"""

from __future__ import annotations

from sieve.config import Campaign
from sieve.enrich import avoided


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
    filt = con.execute("SELECT decision, count(*) FROM filter_decisions GROUP BY 1 ORDER BY 2 DESC").fetchall()
    retry = q("SELECT count(*) FROM filter_decisions WHERE decision = 'retry'")

    lines = [f"# sieve report: {campaign.name}", "",
             "Every number comes from this campaign's database. Nothing is estimated.", "",
             "## Funnel", "", "| Step | Companies |", "|---|---|"]
    lines += [f"| {name} | {n} |" for name, n in funnel]
    lines += ["", "## Outcomes", "",
              "- Filter: " + ", ".join(f"{n} {d}" for d, n in filt),
              "- Bands: " + ", ".join(f"{n} {b}" for b, n in bands),
              f"- Needs review: {q('SELECT count(*) FROM scores WHERE needs_review')}",
              f"- Dropped quotes: {q('SELECT coalesce(sum(dropped_quotes), 0) FROM scores')}",
              f"- Retry (site couldn't be read): {retry}",
              "- Enrichment results: " + (", ".join(f"{n} {s}" for s, n in contacts) or "none yet"),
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
              f"{'$%.3f' % (dollars / verified) if verified else 'n/a'} ({verified} verified) |", ""]
    return "\n".join(lines)
