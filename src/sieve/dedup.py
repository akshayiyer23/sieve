"""Stage 2, dedup.

In: raw places (places_raw) and job posts (jobs). Out: one row per real company (companies).
Normalizes domains (strip www, drop directory and social links) and US phones (10 digits), then
merges rows sharing a domain or a phone. Exact matches only, no fuzzy identity guessing. Job
posts tag a company only when the normalized company name equals one of its normalized names.
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlsplit

# Links that point at a listing on someone else's site, not the company's own website.
DIRECTORY_DOMAINS = {
    "facebook.com", "fb.com", "fb.me", "instagram.com", "linkedin.com", "twitter.com", "x.com",
    "youtube.com", "tiktok.com", "pinterest.com", "yelp.com", "google.com", "goo.gl", "g.page",
    "business.site", "maps.app.goo.gl", "angi.com", "angieslist.com", "homeadvisor.com",
    "thumbtack.com", "houzz.com", "porch.com", "bbb.org", "nextdoor.com", "yellowpages.com",
    "manta.com", "mapquest.com", "linktr.ee", "networx.com", "buildzoom.com", "bark.com",
}

NAME_SUFFIXES = {"llc", "inc", "co", "corp", "corporation", "company", "ltd", "lp", "llp", "pc"}


def normalize_domain(url: str | None) -> str | None:
    """https://www.Example.com/contact -> example.com. Directory and social links -> None."""
    if not url or not url.strip():
        return None
    url = url.strip()
    if "://" not in url:
        url = "http://" + url
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if not host or "." not in host:
        return None
    if any(host == d or host.endswith("." + d) for d in DIRECTORY_DOMAINS):
        return None
    return host


def normalize_phone(phone: str | None) -> str | None:
    """(609) 555-0101 / +1 609.555.0101 -> 6095550101. Anything but a US 10-digit number -> None."""
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits if len(digits) == 10 else None


def normalize_name(name: str | None) -> str | None:
    """"Smith & Sons Heating, LLC." -> "smith and sons heating". Used for exact matching only."""
    if not name:
        return None
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    text = text.replace("&", " and ")
    text = re.sub(r"\\?['`]", "", text)  # "Smith's" (or "Smith\\'s") -> "smiths"
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    words = text.split()
    while words and words[-1] in NAME_SUFFIXES:
        words.pop()
    return " ".join(words) or None


class _UnionFind:
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a: int, b: int) -> None:
        self.parent[self.find(a)] = self.find(b)


def merge_places(places: list[dict]) -> list[dict]:
    """Group places that share a normalized domain or phone (transitively) into companies.

    The place with the most reviews supplies the company's name, rating, address and category.
    """
    uf = _UnionFind(len(places))
    first_seen: dict[tuple[str, str], int] = {}
    for i, p in enumerate(places):
        p["_domain"] = normalize_domain(p.get("website"))
        p["_phone"] = normalize_phone(p.get("phone"))
        for key in (("domain", p["_domain"]), ("phone", p["_phone"])):
            if key[1] is None:
                continue
            if key in first_seen:
                uf.union(i, first_seen[key])
            else:
                first_seen[key] = i

    groups: dict[int, list[dict]] = {}
    for i, p in enumerate(places):
        groups.setdefault(uf.find(i), []).append(p)

    companies = []
    for members in groups.values():
        members.sort(key=lambda p: (p.get("review_count") or 0, p["place_id"]), reverse=True)
        top = members[0]
        domain = next((m["_domain"] for m in members if m["_domain"]), None)
        phone = next((m["_phone"] for m in members if m["_phone"]), None)
        if domain:
            company_id = domain
        elif phone:
            company_id = f"phone:{phone}"
        else:
            company_id = f"place:{top['place_id']}"
        companies.append(
            {
                "company_id": company_id,
                "name": top.get("name"),
                "name_norm": normalize_name(top.get("name")),
                "name_norms": sorted({n for m in members if (n := normalize_name(m.get("name")))}),
                "domain": domain,
                "phone": phone,
                "address": top.get("address"),
                "city": top.get("city"),
                "state": top.get("state"),
                "postal_code": top.get("postal_code"),
                "category": top.get("category"),
                "rating": top.get("rating"),
                "review_count": top.get("review_count"),
                "place_ids": sorted(m["place_id"] for m in members),
            }
        )
    return companies


def tag_hiring(companies: list[dict], jobs: list[dict]) -> int:
    """Attach job posts whose normalized company name exactly equals a company's name.

    Returns how many companies got at least one job post.
    """
    by_name: dict[str, list[dict]] = {}
    for job in jobs:
        if job.get("company_norm"):
            by_name.setdefault(job["company_norm"], []).append(job)
    tagged = 0
    for c in companies:
        matched = [j for n in c["name_norms"] for j in by_name.get(n, [])]
        c["hiring_titles"] = sorted({j["title"] for j in matched if j.get("title")})
        c["hiring_urls"] = sorted({j["url"] for j in matched if j.get("url")})
        tagged += bool(matched)
    return tagged


def build_companies(con) -> dict:
    """Rebuild the companies table from places_raw and jobs. Returns funnel counts."""
    cols = ["place_id", "name", "website", "phone", "address", "city", "state", "postal_code",
            "category", "rating", "review_count"]
    places = [dict(zip(cols, row, strict=True))
              for row in con.execute(f"SELECT {', '.join(cols)} FROM places_raw").fetchall()]
    jobs = [dict(zip(["title", "company_norm", "url"], row, strict=True))
            for row in con.execute("SELECT title, company_norm, url FROM jobs").fetchall()]

    companies = merge_places(places)
    tagged = tag_hiring(companies, jobs)

    con.execute("BEGIN")
    con.execute("DELETE FROM companies")
    if companies:
        con.executemany(
            "INSERT INTO companies VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                [c["company_id"], c["name"], c["name_norm"], c["domain"], c["phone"], c["address"],
                 c["city"], c["state"], c["postal_code"], c["category"], c["rating"],
                 c["review_count"], c["place_ids"], c["hiring_titles"], c["hiring_urls"]]
                for c in companies
            ],
        )
    con.execute("COMMIT")
    return {
        "raw_places": len(places),
        "companies_after_dedup": len(companies),
        "merged_away": len(places) - len(companies),
        "with_domain": sum(1 for c in companies if c["domain"]),
        "job_posts": len(jobs),
        "companies_hiring": tagged,
    }
