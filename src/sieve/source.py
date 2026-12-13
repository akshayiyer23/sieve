"""Stage 1, source broad.

In: campaign config (or --from-csv). Out: raw places, review texts and job posts in DuckDB, then
dedup (stage 2) into the companies table.
Pulls every company in the target area from the Apify Google Maps actor, with no filtering at
the source, and job posts from the Apify Indeed actor. One Maps run per location (all search
terms in it), one Indeed run per query x location. --pilot runs one town, one search term and
about 10 places.
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import re
from pathlib import Path

from sieve import db
from sieve.apify import ActorPricing, ApifyClient, ApifyError
from sieve.config import Campaign
from sieve.dedup import build_companies, normalize_name
from sieve.spend import PlannedCall, price

MAPS = "google_maps"
JOBS = "jobs"
ACTOR_START = "apify-actor-start"

# Indeed output fields we read, checked against a real pilot run on 2026-12-13. postedAt came
# back null on every item; postingDateParsed holds the ISO posting date.
JOB_FIELDS = {"title": "positionName", "company": "company", "location": "location",
              "url": "url", "posted_at": "postingDateParsed"}


def plan_searches(campaign: Campaign, finished: set[str]) -> tuple[list[PlannedCall], int]:
    """Every paid search the campaign needs, minus searches already finished. Unpriced."""
    calls: list[PlannedCall] = []
    maps = campaign.source.google_maps
    for loc in maps.locations:
        key = f"maps|{loc}|{'+'.join(maps.search_terms)}|{maps.max_per_search}|{maps.max_reviews}"
        places = maps.max_per_search * len(maps.search_terms)
        events = {"place-scraped": places, ACTOR_START: 1}
        if maps.max_reviews:
            # Apify charges the place-details add-on for every place it opens to read reviews.
            events["place-details-scraped"] = places
            events["review-scraped"] = places * maps.max_reviews
        calls.append(PlannedCall(
            provider="apify", key=key, kind=MAPS, actor_id=maps.actor_id,
            description=f"Google Maps: {' / '.join(maps.search_terms)} in {loc}",
            events=events,
            payload={
                "searchStringsArray": maps.search_terms,
                "locationQuery": loc,
                "maxCrawledPlacesPerSearch": maps.max_per_search,
                "maxReviews": maps.max_reviews,
                "reviewsSort": maps.reviews_sort,
                "language": maps.language,
            },
        ))
    jobs = campaign.source.jobs
    if jobs:
        n = jobs.max_items_per_search
        for query in jobs.queries:
            for loc in jobs.locations:
                calls.append(PlannedCall(
                    provider="apify", key=f"jobs|{query}|{loc}|{n}", kind=JOBS,
                    actor_id=jobs.actor_id,
                    description=f"Indeed: {query} in {loc}",
                    events={"result": n, ACTOR_START: 1},
                    payload={"position": query, "location": loc, "country": jobs.country,
                             "maxItemsPerSearch": n},
                ))
    todo = [c for c in calls if c.key not in finished]
    return todo, len(calls) - len(todo)


async def price_calls(client: ApifyClient, calls: list[PlannedCall]) -> str:
    """Fill est_usd, min_cap_usd and start events on every call from the actor's live info."""
    tier = await client.user_tier()
    pricing: dict[str, ActorPricing] = {}
    for actor_id in sorted({c.actor_id for c in calls}):
        pricing[actor_id] = await client.actor_pricing(actor_id, tier)
    for c in calls:
        p = pricing[c.actor_id]
        if ACTOR_START in p.prices:
            c.events[ACTOR_START] = p.start_events
        else:
            c.events.pop(ACTOR_START, None)  # e.g. the Indeed actor doesn't charge one
        c.min_cap_usd = p.min_cap_usd
        c.est_usd = price(c.events, p.prices)
    return tier


_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)


def clean_review(text: str | None) -> str | None:
    """Review texts arrive with literal <br> tags; the quote check needs plain text."""
    return _BR.sub("\n", text) if text else text


def parse_place(item: dict) -> tuple[dict, list[dict]] | None:
    place_id = item.get("placeId")
    if not place_id:
        return None
    row = {
        "place_id": place_id,
        "name": item.get("title"),
        "website": item.get("website"),
        "phone": item.get("phone"),
        "address": item.get("address"),
        "city": item.get("city"),
        "state": item.get("state"),
        "postal_code": item.get("postalCode"),
        "category": item.get("categoryName"),
        "rating": item.get("totalScore"),
        "review_count": item.get("reviewsCount"),
        "permanently_closed": item.get("permanentlyClosed"),
    }
    reviews = [
        {"idx": i, "text": clean_review(r.get("text")), "stars": r.get("stars"),
         "published_at": r.get("publishedAtDate")}
        for i, r in enumerate(item.get("reviews") or [])
    ]
    return row, reviews


def parse_job(item: dict) -> dict | None:
    row = {ours: item.get(theirs) for ours, theirs in JOB_FIELDS.items()}
    if not row["company"] and not row["title"]:
        return None
    ident = item.get("id") or row["url"] or json.dumps(item, sort_keys=True)
    row["job_key"] = hashlib.sha256(str(ident).encode()).hexdigest()[:16]
    row["company_norm"] = normalize_name(row["company"])
    return row


def store_places(con, search_key: str, source: str, items: list[dict]) -> int:
    n = 0
    for item in items:
        parsed = parse_place(item)
        if parsed is None:
            continue
        row, reviews = parsed
        con.execute(
            "INSERT OR REPLACE INTO places_raw VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [row["place_id"], source, search_key, row["name"], row["website"], row["phone"],
             row["address"], row["city"], row["state"], row["postal_code"], row["category"],
             row["rating"], row["review_count"], row["permanently_closed"], json.dumps(item)],
        )
        con.execute("DELETE FROM reviews WHERE place_id = ?", [row["place_id"]])
        for r in reviews:
            con.execute(
                "INSERT INTO reviews VALUES (?, ?, ?, ?, ?)",
                [row["place_id"], r["idx"], r["text"], r["stars"], r["published_at"]],
            )
        n += 1
    return n


def store_jobs(con, search_key: str, items: list[dict]) -> int:
    n = 0
    for item in items:
        row = parse_job(item)
        if row is None:
            continue
        con.execute(
            "INSERT OR REPLACE INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [row["job_key"], search_key, row["title"], row["company"], row["company_norm"],
             row["location"], row["url"], row["posted_at"], json.dumps(item)],
        )
        n += 1
    return n


async def run_searches(
    con, client: ApifyClient, run_id: str, calls: list[PlannedCall], concurrency: int = 4
) -> tuple[float, list[str]]:
    """Run every planned search, store results as each finishes. Returns (usd spent, errors)."""
    sem = asyncio.Semaphore(concurrency)
    spent = 0.0
    errors: list[str] = []

    async def one(call: PlannedCall) -> None:
        nonlocal spent
        async with sem:
            try:
                result = await client.run_actor(call.actor_id, call.payload, call.cap_usd)
            except ApifyError as e:
                spent += e.usd
                errors.append(f"{call.description}: {e}")
                con.execute(
                    "INSERT INTO spend VALUES (?, 'apify', ?, ?, NULL, ?, ?)",
                    [run_id, call.key, e.usd, json.dumps({"error": str(e), "run": e.run_id}), db.now()],
                )
                return
        spent += result.usd
        con.execute("BEGIN")
        if call.kind == MAPS:
            n = store_places(con, call.key, MAPS, result.items)
        else:
            n = store_jobs(con, call.key, result.items)
        con.execute(
            "INSERT OR REPLACE INTO searches VALUES (?, ?, ?, ?, ?, ?, ?)",
            [call.key, call.kind, run_id, result.run_id, n, result.usd, db.now()],
        )
        con.execute(
            "INSERT INTO spend VALUES (?, 'apify', ?, ?, NULL, ?, ?)",
            [run_id, call.key, result.usd,
             json.dumps({"run": result.run_id, "events": result.charged_events,
                         "est_usd": call.est_usd, "cap_usd": call.cap_usd}), db.now()],
        )
        con.execute("COMMIT")

    await asyncio.gather(*(one(c) for c in calls))
    return spent, errors


CSV_COLUMNS = ["name", "website", "phone", "address", "city", "state", "postal_code",
               "category", "rating", "review_count"]


def load_csv(con, path: Path) -> int:
    """Manual fallback: load companies from a CSV with at least name plus website or phone."""
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        missing = {"name"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path.name} needs a 'name' column; it has {reader.fieldnames}")
        items = []
        for row in reader:
            if not row.get("name") or not (row.get("website") or row.get("phone")):
                continue
            digest = hashlib.sha256(f"{row.get('name')}|{row.get('website')}|{row.get('phone')}".encode())
            items.append({
                "placeId": f"csv:{digest.hexdigest()[:16]}",
                "title": row["name"], "website": row.get("website"), "phone": row.get("phone"),
                "address": row.get("address"), "city": row.get("city"), "state": row.get("state"),
                "postalCode": row.get("postal_code"), "categoryName": row.get("category"),
                "totalScore": float(row["rating"]) if row.get("rating") else None,
                "reviewsCount": int(row["review_count"]) if row.get("review_count") else None,
            })
    con.execute("BEGIN")
    n = store_places(con, f"csv|{path.name}", "csv", items)
    con.execute("COMMIT")
    return n


def finish(con, run_id: str, spent: float, errors: list[str], extra: dict | None = None) -> dict:
    """Dedup (stage 2), then close the run with its funnel counts."""
    counts = build_companies(con)
    counts.update(extra or {})
    counts["errors"] = len(errors)
    status = "success" if not errors else "partial"
    db.finish_run(con, run_id, status, counts, spent, "\n".join(errors) or None)
    return counts
