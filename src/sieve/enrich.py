"""Stage 7, enrich (only now).

In: kept companies (stage 6). Out: one contact per company (owner, president, founder, CEO or
GM) with an email. Apollo people search (0 credits) finds people at the kept domain; people
match (charged only when it returns data) reveals one person's email. Every response is
cached, the credit cap is enforced, and the run logs credits spent and enrichments avoided.
Refuses any company that was not scored and kept: that is hard rule 1.

API facts (docs.apollo.io, checked 2026-12-15): both endpoints take their parameters in the
query string with the `x-api-key` header. Search returns `people` with `id`, `first_name`,
`last_name_obfuscated`, `title`, `has_email`, no emails. Match takes `id`; it charges 1
credit for email or demographics and 0 when `match_confidence` is "none". `email_status`
values are not documented, so only "verified" counts as verified. 429 means rate limited;
wait `retry-after` seconds.
"""

from __future__ import annotations

import asyncio
import json
import re

import httpx

from sieve import cache, db
from sieve.config import Campaign

API = "https://api.apollo.io/api/v1"
SEARCH = "mixed_people/api_search"
MATCH = "people/match"
MAX_RETRY_WAIT_S = 60


class NotKept(Exception):
    """Raised when something asks to enrich a company stage 6 didn't keep."""


class CreditCapReached(Exception):
    pass


class ApolloError(Exception):
    pass


class ApolloClient:
    """Calls Apollo, through the cache. Tests pass an httpx.MockTransport."""

    def __init__(self, http: httpx.AsyncClient, api_key: str, retry_wait_s: float = MAX_RETRY_WAIT_S):
        self.http = http
        self.api_key = api_key
        self.retry_wait_s = retry_wait_s

    async def _post(self, endpoint: str, params: list[tuple[str, str]]) -> dict:
        for attempt in (1, 2):
            r = await self.http.post(f"{API}/{endpoint}", params=params, timeout=30,
                                     headers={"x-api-key": self.api_key, "accept": "application/json"})
            if r.status_code == 429 and attempt == 1:
                await asyncio.sleep(min(float(r.headers.get("retry-after") or 60), self.retry_wait_s))
                continue
            if r.status_code >= 400:
                raise ApolloError(f"{endpoint}: HTTP {r.status_code}: {r.text[:200]}")
            return r.json()
        raise ApolloError(f"{endpoint}: still rate limited after one retry")

    async def search(self, con, domain: str, titles: list[str]) -> tuple[dict, bool]:
        """(response, from_cache). 0 credits."""
        key = {"domain": domain, "titles": titles}
        hit = cache.get(con, "apollo", SEARCH, key)
        if hit is not None:
            return hit, True
        params = [("q_organization_domains_list[]", domain), *[("person_titles[]", t) for t in titles],
                  ("page", "1"), ("per_page", "10" if titles else "25")]
        resp = await self._post(SEARCH, params)
        cache.put(con, "apollo", SEARCH, key, resp)
        return resp, False

    async def match(self, con, person_id: str) -> tuple[dict, bool]:
        """(response, from_cache). Charged only when Apollo returns data."""
        key = {"id": person_id, "reveal_personal_emails": False, "reveal_phone_number": False}
        hit = cache.get(con, "apollo", MATCH, key)
        if hit is not None:
            return hit, True
        params = [("id", person_id), ("reveal_personal_emails", "false"), ("reveal_phone_number", "false")]
        resp = await self._post(MATCH, params)
        cache.put(con, "apollo", MATCH, key, resp)
        return resp, False


def pick_person(people: list[dict], titles: list[str]) -> dict | None:
    """The best match for the title list (earlier titles first), preferring people Apollo
    says have an email."""
    def rank(p: dict) -> tuple[int, int]:
        title = (p.get("title") or "").lower()
        pos = next((i for i, t in enumerate(titles) if t.lower() in title), len(titles))
        return (0 if p.get("has_email") else 1, pos)

    candidates = [p for p in people if p.get("id") or p.get("person_id")]
    return min(candidates, key=rank) if candidates else None


def credits_charged(resp: dict) -> int:
    """Apollo's rule: 1 credit when match returns email or demographics, 0 when
    match_confidence is "none" or no person comes back."""
    person = resp.get("person") or {}
    if not person or person.get("match_confidence") == "none":
        return 0
    return 1


def require_kept(con, company_id: str) -> None:
    row = con.execute("SELECT kept FROM cut_list WHERE company_id = ?", [company_id]).fetchone()
    if not row or not row[0]:
        raise NotKept(f"{company_id} was not scored and kept by stage 6; refusing to enrich it")


def pending(con) -> list[tuple[str, str]]:
    """(company_id, domain) for kept companies with no contact row yet."""
    return con.execute("""
        SELECT k.company_id, c.domain FROM cut_list k JOIN companies c USING (company_id)
        WHERE k.kept AND k.company_id NOT IN (SELECT company_id FROM contacts) ORDER BY k.rank
    """).fetchall()


def credits_spent(con) -> float:
    return con.execute("SELECT coalesce(sum(credits), 0) FROM spend WHERE provider = 'apollo'").fetchone()[0]


async def enrich_company(con, run_id: str, client: ApolloClient, company_id: str, domain: str,
                         titles: list[str], credit_cap: float) -> dict:
    """Search, then match one person. Writes the contact row and logs credits."""
    require_kept(con, company_id)
    found, _ = await client.search(con, domain, titles)
    person = pick_person(found.get("people") or [], titles)
    row = {"status": "no_person", "apollo_person_id": None, "first_name": None, "last_name": None,
           "title": None, "email": None, "email_status": None, "match_confidence": None, "credits": 0}
    if person:
        pid = person.get("id") or person.get("person_id")
        row.update(apollo_person_id=pid, first_name=person.get("first_name"), title=person.get("title"))
        if credits_spent(con) + 1 > credit_cap:
            raise CreditCapReached(f"the next match could take credits past the cap of {credit_cap:g}")
        matched, from_cache = await client.match(con, pid)
        p = matched.get("person") or {}
        credits = 0 if from_cache else credits_charged(matched)
        email, status = p.get("email"), p.get("email_status")
        row.update(first_name=p.get("first_name") or row["first_name"], last_name=p.get("last_name"),
                   title=p.get("title") or row["title"], email=email, email_status=status,
                   match_confidence=p.get("match_confidence"), credits=credits,
                   status="verified" if email and status == "verified" else "unverified_email" if email
                   else "no_email")
        con.execute("INSERT INTO spend VALUES (?, 'apollo', ?, NULL, ?, ?, ?)",
                    [run_id, f"match|{company_id}", credits,
                     json.dumps({"from_cache": from_cache, "match_confidence": row["match_confidence"]}), db.now()])
    con.execute("INSERT OR REPLACE INTO contacts (company_id, status, apollo_person_id, first_name, last_name, title, "
                "email, email_status, match_confidence, credits, run_id, enriched_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [company_id, row["status"], row["apollo_person_id"], row["first_name"], row["last_name"],
                 row["title"], row["email"], row["email_status"], row["match_confidence"], row["credits"],
                 run_id, db.now()])
    return row


async def enrich_pending(con, run_id: str, client: ApolloClient, campaign: Campaign,
                         credit_cap: float) -> tuple[dict, list[str]]:
    """Enrich every kept company without a contact, one at a time (simple to keep under the
    rate limits and the credit cap). Returns (counts, errors)."""
    counts = {"enriched": 0, "verified": 0, "unverified_email": 0, "no_email": 0, "no_person": 0, "credits": 0.0}
    errors: list[str] = []
    for company_id, domain in pending(con):
        try:
            row = await enrich_company(con, run_id, client, company_id, domain, campaign.enrich.titles, credit_cap)
        except CreditCapReached as e:
            errors.append(str(e))
            break
        except (ApolloError, httpx.HTTPError) as e:
            errors.append(f"{company_id}: {e}"[:300])
            continue
        counts["enriched"] += 1
        counts[row["status"]] += 1
        counts["credits"] += row["credits"]
    return counts, errors


def fallback_pick(people: list[dict], words: list[str]) -> dict | None:
    """The person whose title contains the earliest fallback word (whole word), preferring
    people Apollo says have an email. Nobody else is matched."""
    def pos(p: dict) -> int:
        title = (p.get("title") or "").lower()
        return next((i for i, w in enumerate(words) if re.search(rf"\b{re.escape(w.lower())}\b", title)), -1)

    fits = [p for p in people if (p.get("id") or p.get("person_id")) and pos(p) >= 0]
    return min(fits, key=lambda p: (0 if p.get("has_email") else 1, pos(p))) if fits else None


def fallback_pending(con) -> list[tuple[str, str]]:
    """(company_id, domain): kept, the title search found nobody, no owner name on the
    website, and no open search yet."""
    return con.execute("""
        SELECT k.company_id, c.domain FROM cut_list k JOIN companies c USING (company_id)
        JOIN contacts t USING (company_id)
        WHERE k.kept AND t.status = 'no_person' AND t.fallback IS NULL
          AND k.company_id NOT IN (SELECT company_id FROM site_contacts WHERE kind = 'name')
        ORDER BY k.rank
    """).fetchall()


def fallback_credits(con) -> float:
    return con.execute("SELECT coalesce(sum(credits), 0) FROM spend WHERE provider = 'apollo' "
                       "AND item LIKE 'match_fallback|%'").fetchone()[0]


async def fallback_company(con, run_id: str, client: ApolloClient, company_id: str, domain: str,
                           words: list[str], max_credits: float, credit_cap: float) -> dict:
    """Search by domain alone (0 credits); match only a person whose title fits `words`."""
    require_kept(con, company_id)
    found, _ = await client.search(con, domain, [])
    people = found.get("people") or []
    person = fallback_pick(people, words)
    result = {"people_seen": len(people), "titles_seen": [p.get("title") for p in people], "status": "no_person",
              "credits": 0}
    if person:
        if fallback_credits(con) + 1 > max_credits or credits_spent(con) + 1 > credit_cap:
            raise CreditCapReached(f"the next match would pass the fallback cap of {max_credits:g} credits")
        pid = person.get("id") or person.get("person_id")
        matched, from_cache = await client.match(con, pid)
        p = matched.get("person") or {}
        credits = 0 if from_cache else credits_charged(matched)
        email, status = p.get("email"), p.get("email_status")
        result.update(credits=credits, status="verified" if email and status == "verified"
                      else "unverified_email" if email else "no_email")
        con.execute("INSERT INTO spend VALUES (?, 'apollo', ?, NULL, ?, ?, ?)",
                    [run_id, f"match_fallback|{company_id}", credits,
                     json.dumps({"from_cache": from_cache, "match_confidence": p.get("match_confidence")}), db.now()])
        con.execute("""UPDATE contacts SET status = ?, apollo_person_id = ?, first_name = ?, last_name = ?, title = ?,
                       email = ?, email_status = ?, match_confidence = ?, credits = credits + ?, run_id = ?,
                       enriched_at = ? WHERE company_id = ?""",
                    [result["status"], pid, p.get("first_name") or person.get("first_name"), p.get("last_name"),
                     p.get("title") or person.get("title"), email, status, p.get("match_confidence"), credits,
                     run_id, db.now(), company_id])
    con.execute("UPDATE contacts SET fallback = 'no_titles' WHERE company_id = ?", [company_id])
    return result


async def fallback_pending_run(con, run_id: str, client: ApolloClient, campaign: Campaign,
                               credit_cap: float) -> tuple[dict, list[str]]:
    counts = {"searched": 0, "people_seen": 0, "matched": 0, "verified": 0, "unverified_email": 0, "no_email": 0,
              "no_fit": 0, "credits": 0.0}
    errors: list[str] = []
    words, max_credits = campaign.enrich.fallback_titles, campaign.enrich.fallback_max_credits
    for company_id, domain in fallback_pending(con):
        try:
            r = await fallback_company(con, run_id, client, company_id, domain, words, max_credits, credit_cap)
        except CreditCapReached as e:
            errors.append(str(e))
            break
        except (ApolloError, httpx.HTTPError) as e:
            errors.append(f"{company_id}: {e}"[:300])
            continue
        counts["searched"] += 1
        counts["people_seen"] += r["people_seen"]
        if r["status"] == "no_person":
            counts["no_fit"] += 1
        else:
            counts["matched"] += 1
            counts[r["status"]] += 1
        counts["credits"] += r["credits"]
    return counts, errors


def avoided(con) -> dict:
    """Enrichments avoided: companies we never paid to enrich."""
    q = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
    return {
        "scored_not_enriched": q("SELECT count(*) FROM scores WHERE company_id NOT IN (SELECT company_id FROM contacts)"),
        "sourced_not_enriched": q("SELECT count(*) FROM companies WHERE company_id NOT IN (SELECT company_id FROM contacts)"),
    }
