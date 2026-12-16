"""Stage 7, website fallback (free).

In: kept companies without a verified Apollo email, and the pages stage 3 already read. Out:
public emails and owner / founder names found in that text, each with the word-for-word
quote and URL it came from, checked by code against the page (the same check as classify).
No model and no API: plain regex over stored text. Rows are marked source = website.

Rules:
- Emails: every address in the page text, minus placeholder and vendor domains. When one
  match ends with another ("Emailjo@x.com" and "jo@x.com", from a label glued to the address
  by text extraction), the shorter one is kept. The best email is on the company's domain,
  then a free-mail domain, then anything else; personal addresses before info@ / office@.
- Names: a capitalized first + last name next to owner, founder, president, CEO or
  proprietor ("Owner Jane Doe", "Jane Doe, founder", "owned by Jane Doe"). A name in the same
  sentence as a year before 1980 is history (a founder from 1909), not a contact. When the
  title comes first, the word before it must be "our", "the", "meet" or similar, or
  punctuation: "bank president Jamie Doe" is another organization's president.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sieve import db
from sieve.enrich import require_kept
from sieve.verify import Source, find_quote

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
IGNORED_EMAIL_DOMAINS = ("example.", "sentry", "wix.com", "wixpress.com", "godaddy.com", "domain.com",
                         "email.com", "yourdomain", "yoursite")
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")
FREE_MAIL = {"gmail.com", "yahoo.com", "aol.com", "hotmail.com", "outlook.com", "icloud.com", "verizon.net",
             "optonline.net", "comcast.net", "msn.com", "live.com"}
GENERIC_LOCAL = re.compile(r"^(info|office|service|services|contact|sales|support|admin|hello|mail|schedul\w*|"
                           r"dispatch|booking|appoint\w*|help|team|customerservice|cs)$", re.I)

_TITLE = r"(?i:owner|co-owner|founder|co-founder|president|ceo|proprietor)"
_NAME = r"([A-Z][a-z]+(?: [A-Z]\.)? [A-Z][a-zA-Z'’-]+(?:,? (?:Jr|Sr|III|II)\.?)?)"
NAME_PATTERNS = [
    re.compile(rf"\b{_TITLE}[,:]? (?:(?i:is) )?{_NAME}"),
    re.compile(rf"\b{_NAME},? (?:(?i:the|our) )?{_TITLE}\b"),
    re.compile(rf"\b(?i:owned|founded|operated|run) (?i:and (?:operated|owned) )?(?i:by) {_NAME}"),
]
OLD_YEAR = re.compile(r"\b(1[0-8]\d\d|19[0-7]\d)\b")
OK_BEFORE_TITLE = {"our", "the", "meet", "and", "as", "is", "company", "business"}


@dataclass
class Found:
    kind: str          # email | name
    value: str
    title: str | None
    quote: str
    url: str


def _email_rank(email: str, domain: str | None) -> tuple[int, int]:
    local, _, host = email.lower().partition("@")
    host_rank = 0 if domain and (host == domain or host.endswith("." + domain)) else 1 if host in FREE_MAIL else 2
    return host_rank, 1 if GENERIC_LOCAL.match(local) else 0


def find_emails(pages: list[tuple[str, str]], domain: str | None) -> list[Found]:
    """Every usable email in the pages, best first, one Found per address (first page it's on)."""
    seen: dict[str, Found] = {}
    for url, text in pages:
        for m in EMAIL_RE.finditer(text or ""):
            email = m.group(0).rstrip(".")
            low = email.lower()
            if low.endswith(IMAGE_SUFFIXES) or any(d in low.partition("@")[2] for d in IGNORED_EMAIL_DOMAINS):
                continue
            seen.setdefault(low, Found("email", email, None, email, url))
    keep = [f for k, f in seen.items() if not any(o != k and k.endswith(o) for o in seen)]
    return sorted(keep, key=lambda f: _email_rank(f.value, domain))


def find_names(pages: list[tuple[str, str]], company_name: str) -> list[Found]:
    """Owner / founder names with the sentence part that names them."""
    company_words = set(re.findall(r"[a-z]+", company_name.lower()))
    out: list[Found] = []
    for url, text in pages:
        for pattern in NAME_PATTERNS:
            for m in pattern.finditer(text or ""):
                name = m.group(1)
                before = re.search(r"([A-Za-z]+) $", text[:m.start()])
                if pattern is NAME_PATTERNS[0] and before and before.group(1).lower() not in OK_BEFORE_TITLE:
                    continue                       # "bank president Jamie Doe" is someone else's president
                if set(re.findall(r"[a-z]+", name.lower())) <= company_words:
                    continue                       # "Jane Doe Heating, president" is the company, not a person
                start = text.rfind(". ", 0, m.start()) + 1
                end = text.find(". ", m.end())
                if OLD_YEAR.search(text[start:end if end >= 0 else len(text)]):
                    continue                       # a founder from 1909 is history, not a contact
                hit = re.search(_TITLE, m.group(0))
                title = hit.group(0).lower() if hit else "owner"      # "owned and operated by Jane Doe"
                if all(f.value != name for f in out):
                    out.append(Found("name", name, title, m.group(0), url))
    return out


def verified(found: Found, pages: list[tuple[str, str]]) -> bool:
    """The quote must be on the page it cites (same check as classify quotes)."""
    sources = [Source.of(url, "page", text) for url, text in pages if text]
    hit = find_quote(found.quote, sources, found.url)
    return hit is not None and hit.url == found.url


def pending(con) -> list[tuple[str, str, str | None]]:
    """(company_id, name, domain) for kept companies with no verified Apollo email and no
    website lookup yet."""
    return con.execute("""
        SELECT k.company_id, c.name, c.domain FROM cut_list k JOIN companies c USING (company_id)
        LEFT JOIN contacts t USING (company_id)
        WHERE k.kept AND coalesce(t.status, '') <> 'verified'
          AND k.company_id NOT IN (SELECT company_id FROM site_lookups) ORDER BY k.rank
    """).fetchall()


def look_up(con, company_id: str, name: str, domain: str | None) -> list[Found]:
    """Find, check and store website contacts for one kept company."""
    require_kept(con, company_id)              # same hard rule as Apollo: kept companies only
    pages = con.execute("SELECT url, text FROM pages WHERE company_id = ? AND text IS NOT NULL ORDER BY url",
                        [company_id]).fetchall()
    found = [f for f in find_emails(pages, domain) + find_names(pages, name) if verified(f, pages)]
    for rank, f in enumerate(found):
        con.execute("INSERT OR REPLACE INTO site_contacts VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [company_id, f.kind, f.value, f.title, f.quote, f.url, rank, db.now()])
    con.execute("INSERT OR REPLACE INTO site_lookups VALUES (?, ?)", [company_id, db.now()])
    return found


def look_up_pending(con) -> dict:
    counts = {"looked_up": 0, "with_email": 0, "with_name": 0}
    for company_id, name, domain in pending(con):
        found = look_up(con, company_id, name, domain)
        counts["looked_up"] += 1
        counts["with_email"] += any(f.kind == "email" for f in found)
        counts["with_name"] += any(f.kind == "name" for f in found)
    return counts


def best(con, company_id: str, kind: str) -> tuple[str, str | None, str, str] | None:
    """(value, title, quote, url) of the best stored website email or name."""
    return con.execute("SELECT value, title, quote, url FROM site_contacts WHERE company_id = ? AND kind = ? "
                       "ORDER BY rank LIMIT 1", [company_id, kind]).fetchone()
