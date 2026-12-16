"""Stage 8b, export.

In: kept companies with their contact, score and first line. Out: out/<campaign>/leads.csv,
one row per kept company, ready to import into a sequencer. Companies with no email are kept
in the file with an empty email, so nothing is silently filtered.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path

from sieve.config import Campaign
from sieve.personalize import Signal, strongest_signal

LEAD_COLUMNS = ["company", "website", "city", "contact_name", "title", "email", "email_status", "score",
                "score_breakdown", "strongest_quote", "quote_url", "first_line"]


@dataclass
class Lead:
    company_id: str
    name: str
    domain: str | None
    city: str | None
    score: int
    breakdown: str
    signal: Signal | None
    contact: tuple | None     # (first_name, last_name, title, email, email_status)
    first_line: str | None
    summary: str | None = None    # stage 3 site summary: company details for the first line


def kept_leads(con, campaign: Campaign) -> list[Lead]:
    rows = con.execute("""
        SELECT k.company_id, c.name, c.domain, c.city, s.score, s.score_breakdown, s.signals, s.answers,
               t.first_name, t.last_name, t.title, t.email, t.email_status, t.company_id IS NOT NULL, f.line,
               p.summary
        FROM cut_list k JOIN companies c USING (company_id) JOIN scores s USING (company_id)
        LEFT JOIN contacts t USING (company_id) LEFT JOIN first_lines f USING (company_id)
        LEFT JOIN scrapes p USING (company_id)
        WHERE k.kept ORDER BY k.rank
    """).fetchall()
    out = []
    for (cid, name, domain, city, score, breakdown, signals, answers, first, last, title, email, status,
         has_contact, line, summary) in rows:
        jobs = con.execute("SELECT j.title, j.url FROM companies c JOIN jobs j ON list_contains(c.hiring_urls, j.url) "
                           "WHERE c.company_id = ? ORDER BY j.posted_at DESC", [cid]).fetchall()
        sig = strongest_signal(campaign, signals or [], json.loads(answers), jobs)
        out.append(Lead(cid, name, domain, city, score, breakdown, sig,
                        (first, last, title, email, status) if has_contact else None, line, summary))
    return out


def write_leads(leads: list[Lead], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LEAD_COLUMNS)
        w.writeheader()
        for ld in leads:
            first, last, title, email, status = ld.contact or (None,) * 5
            w.writerow({
                "company": ld.name, "website": f"https://{ld.domain}/" if ld.domain else "", "city": ld.city or "",
                "contact_name": " ".join(x for x in (first, last) if x), "title": title or "",
                "email": email or "", "email_status": status or ("no contact found" if ld.contact else ""),
                "score": ld.score, "score_breakdown": ld.breakdown,
                "strongest_quote": (ld.signal.quote if ld.signal else "") or "",
                "quote_url": (ld.signal.url if ld.signal else "") or "", "first_line": ld.first_line or "",
            })
