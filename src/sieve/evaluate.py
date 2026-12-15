"""sieve eval: compare hand labels to computed bands.

In: labels CSV (domain,label,note) labeled before looking at any scores. Out: accuracy, a
confusion matrix and every miss with its point breakdown. --holdout runs once with the points
table frozen. Tuning edits the points table only, never the labels. The comparison isn't built
yet; `blind_sample` writes the sheet to label.
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

BLIND_COLUMNS = ["name", "website", "google_maps_url", "rating", "review_count", "label"]


def blind_sample(con, n: int = 50, seed: int = 7) -> list[dict]:
    """`n` scored companies spread across the whole score range, in random order, with nothing
    that hints at their score: no score, band, answers or quotes. The rows are picked at
    evenly spaced ranks of the sorted scores, so high and low scorers are both in it."""
    rows = con.execute("""
        SELECT c.name, c.domain, c.rating, c.review_count,
               (SELECT coalesce(json_extract_string(p.raw, '$.url'),
                                'https://www.google.com/maps/place/?q=place_id:' || p.place_id)
                FROM places_raw p WHERE list_contains(c.place_ids, p.place_id) LIMIT 1)
        FROM scores s JOIN companies c USING (company_id)
        ORDER BY s.score DESC, c.company_id
    """).fetchall()
    if len(rows) > n:
        step = len(rows) / n
        rows = [rows[int(i * step)] for i in range(n)]
    out = [{"name": name, "website": f"https://{domain}/" if domain else "", "google_maps_url": url or "",
            "rating": "" if rating is None else rating, "review_count": "" if reviews is None else reviews,
            "label": ""} for name, domain, rating, reviews, url in rows]
    random.Random(seed).shuffle(out)
    return out


def write_blind(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=BLIND_COLUMNS)
        w.writeheader()
        w.writerows(rows)
