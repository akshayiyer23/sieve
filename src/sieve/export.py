"""Stage 8b, export.

In: kept companies with their contact, score and first line. Out: out/<campaign>/leads.csv,
one row per kept company, ready to import into a sequencer. Companies with no email are kept
in the file with an empty email, so nothing is silently filtered.

Contact precedence: an Apollo verified email; else a public email from the website (not
verified, with its quote and URL); else phone only. The name is Apollo's person, else an owner
named on the website. Every row has the Google Maps phone. `next_action` comes from code:
verified email -> email, website email -> email (verify first), phone only -> call, and a
company the cut didn't keep -> skip (such companies aren't in the file).
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path

from sieve import site_contacts
from sieve.config import Campaign
from sieve.personalize import Signal, strongest_signal

LEAD_COLUMNS = ["company", "website", "city", "phone", "contact_name", "title", "email", "email_status",
                "contact_source", "contact_quote", "contact_quote_url", "score", "score_breakdown",
                "strongest_quote", "quote_url", "first_line", "next_action"]
NEXT_ACTIONS = {"verified email": "email", "website email": "email (verify first)", "phone only": "call"}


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
    phone: str | None = None      # Google Maps phone, 10 digits
    site_email: tuple | None = None   # (value, title, quote, url) from the website fallback
    site_name: tuple | None = None


def outcome(ld: Lead) -> str:
    """verified email | website email | phone only."""
    if ld.contact and ld.contact[3] and ld.contact[4] == "verified":
        return "verified email"
    return "website email" if ld.site_email else "phone only"


def next_action(kind: str, kept: bool = True) -> str:
    """The recommended step for a row, from its contact outcome. No model."""
    return NEXT_ACTIONS[kind] if kept else "skip"


def e164(phone: str | None) -> str:
    digits = "".join(ch for ch in phone or "" if ch.isdigit())
    return f"+1{digits[-10:]}" if len(digits) >= 10 else ""


def kept_leads(con, campaign: Campaign) -> list[Lead]:
    rows = con.execute("""
        SELECT k.company_id, c.name, c.domain, c.city, s.score, s.score_breakdown, s.signals, s.answers,
               t.first_name, t.last_name, t.title, t.email, t.email_status, t.company_id IS NOT NULL, f.line,
               p.summary, c.phone
        FROM cut_list k JOIN companies c USING (company_id) JOIN scores s USING (company_id)
        LEFT JOIN contacts t USING (company_id) LEFT JOIN first_lines f USING (company_id)
        LEFT JOIN scrapes p USING (company_id)
        WHERE k.kept ORDER BY k.rank
    """).fetchall()
    out = []
    for (cid, name, domain, city, score, breakdown, signals, answers, first, last, title, email, status,
         has_contact, line, summary, phone) in rows:
        jobs = con.execute("SELECT j.title, j.url FROM companies c JOIN jobs j ON list_contains(c.hiring_urls, j.url) "
                           "WHERE c.company_id = ? ORDER BY j.posted_at DESC", [cid]).fetchall()
        sig = strongest_signal(campaign, signals or [], json.loads(answers), jobs)
        out.append(Lead(cid, name, domain, city, score, breakdown, sig,
                        (first, last, title, email, status) if has_contact else None, line, summary, phone,
                        site_contacts.best(con, cid, "email"), site_contacts.best(con, cid, "name")))
    return out


def write_leads(leads: list[Lead], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LEAD_COLUMNS)
        w.writeheader()
        for ld in leads:
            first, last, title, email, status = ld.contact or (None,) * 5
            name = " ".join(x for x in (first, last) if x)
            source, quote, quote_url = ("apollo" if name else ""), "", ""
            if not name and ld.site_name:
                name, title, quote, quote_url = ld.site_name[0], ld.site_name[1], ld.site_name[2], ld.site_name[3]
                source = "website"
            kind = outcome(ld)
            if kind == "website email":
                email, status = ld.site_email[0], "website (not verified)"
                quote, quote_url = ld.site_email[2], ld.site_email[3]
                source = "apollo name + website email" if source == "apollo" else "website"
            elif kind == "phone only":
                email, status = "", "phone only" + (f" (Apollo email {status})" if status else "")
            w.writerow({
                "company": ld.name, "website": f"https://{ld.domain}/" if ld.domain else "", "city": ld.city or "",
                "phone": e164(ld.phone), "contact_name": name, "title": title or "",
                "email": email or "", "email_status": status, "contact_source": source,
                "contact_quote": quote, "contact_quote_url": quote_url,
                "score": ld.score, "score_breakdown": ld.breakdown,
                "strongest_quote": (ld.signal.quote if ld.signal else "") or "",
                "quote_url": (ld.signal.url if ld.signal else "") or "", "first_line": ld.first_line or "",
                "next_action": next_action(kind),
            })
