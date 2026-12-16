"""sieve eval: compare hand labels to computed bands.

In: labels CSV (domain,label,note) labeled before looking at any scores. Out: accuracy, a
confusion matrix and every miss with its point breakdown. --holdout runs once with the points
table frozen. Tuning edits the points table only, never the labels. `blind_sample` writes the
sheet to label.

Labels match companies by website domain (the `domain` or `website` column), else by exact
normalized name. A disqualified company counts as "bad". Each run is stored in `eval_runs` with
the sha of the labels file and of the points table; a second --holdout run on the same labels
is refused.
"""

from __future__ import annotations

import csv
import hashlib
import json
import random
from dataclasses import dataclass
from pathlib import Path

from sieve import db
from sieve.dedup import normalize_domain, normalize_name

LABELS = ("great", "okay", "bad")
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


@dataclass
class Row:
    name: str
    label: str
    band: str | None          # computed band, None if the company isn't scored
    score: int | None
    breakdown: str
    kept: bool
    confidence: str | None
    needs_review: bool

    @property
    def predicted(self) -> str | None:
        return "bad" if self.band == "disqualified" else self.band


def read_labels(path: Path) -> list[dict]:
    """Rows with a great / okay / bad label. Blank labels are skipped; anything else is an error."""
    with path.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    out = []
    for i, r in enumerate(rows, start=2):
        label = (r.get("label") or "").strip().lower()
        if not label:
            continue
        if label not in LABELS:
            raise ValueError(f"{path.name} line {i}: label {label!r} is not great, okay or bad")
        out.append({"domain": normalize_domain(r.get("domain") or r.get("website")), "name": r.get("name") or "",
                    "label": label})
    return out


def compare(con, labels: list[dict]) -> tuple[list[Row], list[dict]]:
    """(matched rows, labels that match no company)."""
    found, missing = [], []
    for lb in labels:
        hit = None
        if lb["domain"]:
            hit = con.execute("SELECT company_id FROM companies WHERE domain = ? LIMIT 1", [lb["domain"]]).fetchone()
        if not hit and lb["name"]:
            hit = con.execute("SELECT company_id FROM companies WHERE name_norm = ? LIMIT 1",
                              [normalize_name(lb["name"])]).fetchone()
        if not hit:
            missing.append(lb)
            continue
        r = con.execute("""
            SELECT c.name, s.band, s.score, s.score_breakdown, coalesce(k.kept, false), s.confidence,
                   coalesce(s.needs_review, false)
            FROM companies c LEFT JOIN scores s USING (company_id) LEFT JOIN cut_list k USING (company_id)
            WHERE c.company_id = ?
        """, [hit[0]]).fetchone()
        name, band, score, breakdown, kept, confidence, review = r
        found.append(Row(name, lb["label"], band, score, breakdown or "", kept, confidence, review))
    return found, missing


def confusion(rows: list[Row]) -> dict[str, dict[str, int]]:
    """matrix[label][predicted], scored rows only."""
    m = {a: {b: 0 for b in LABELS} for a in LABELS}
    for r in rows:
        if r.predicted:
            m[r.label][r.predicted] += 1
    return m


def accuracy(rows: list[Row]) -> float | None:
    scored = [r for r in rows if r.predicted]
    return sum(r.label == r.predicted for r in scored) / len(scored) if scored else None


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def points_sha(points) -> str:
    return hashlib.sha256(json.dumps(points.model_dump(), sort_keys=True).encode()).hexdigest()


def record_run(con, labels_sha: str, pts_sha: str, holdout: bool, n: int, acc: float | None) -> None:
    if holdout and con.execute("SELECT 1 FROM eval_runs WHERE labels_sha = ? AND holdout",
                               [labels_sha]).fetchone():
        raise ValueError("a holdout run already exists for these labels; the holdout runs once")
    con.execute("INSERT INTO eval_runs VALUES (?, ?, ?, ?, ?, ?)", [labels_sha, pts_sha, holdout, n, acc, db.now()])
