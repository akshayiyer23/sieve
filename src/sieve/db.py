"""DuckDB storage: one database file per campaign at data/<campaign>.duckdb.

Pilot runs write to data/<campaign>.pilot.duckdb so they never mix with a full run. Every stage
reads its inputs from and writes its outputs to this file, so runs are resumable (finished
searches are skipped) and auditable (the runs table records each stage's counts, spend and
errors).
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from sieve.config import ROOT

DATA_DIR = ROOT / "data"

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id VARCHAR PRIMARY KEY,
    stage VARCHAR NOT NULL,
    campaign VARCHAR NOT NULL,
    pilot BOOLEAN NOT NULL,
    started_at TIMESTAMP NOT NULL,
    finished_at TIMESTAMP,
    status VARCHAR NOT NULL,          -- running | success | partial | failed | aborted
    counts JSON,
    est_usd DOUBLE,
    spent_usd DOUBLE,
    error VARCHAR
);

CREATE TABLE IF NOT EXISTS spend (
    run_id VARCHAR NOT NULL,
    provider VARCHAR NOT NULL,        -- apify | anthropic | apollo
    item VARCHAR NOT NULL,            -- e.g. the search key
    usd DOUBLE,
    credits DOUBLE,
    detail JSON,
    logged_at TIMESTAMP NOT NULL
);

-- One row per finished paid search. A re-run skips these, so it never pays twice.
CREATE TABLE IF NOT EXISTS searches (
    search_key VARCHAR PRIMARY KEY,   -- e.g. maps|Austin, TX, USA|dentist|10|10
    source VARCHAR NOT NULL,          -- google_maps | jobs | csv
    run_id VARCHAR NOT NULL,
    apify_run_id VARCHAR,
    items INTEGER NOT NULL,
    usd DOUBLE,
    finished_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS places_raw (
    place_id VARCHAR PRIMARY KEY,
    source VARCHAR NOT NULL,
    search_key VARCHAR NOT NULL,
    name VARCHAR,
    website VARCHAR,
    phone VARCHAR,
    address VARCHAR,
    city VARCHAR,
    state VARCHAR,
    postal_code VARCHAR,
    category VARCHAR,
    rating DOUBLE,
    review_count INTEGER,
    permanently_closed BOOLEAN,
    raw JSON
);

CREATE TABLE IF NOT EXISTS reviews (
    place_id VARCHAR NOT NULL,
    idx INTEGER NOT NULL,
    text VARCHAR,
    stars DOUBLE,
    published_at VARCHAR,
    PRIMARY KEY (place_id, idx)
);

CREATE TABLE IF NOT EXISTS jobs (
    job_key VARCHAR PRIMARY KEY,
    search_key VARCHAR NOT NULL,
    title VARCHAR,
    company VARCHAR,
    company_norm VARCHAR,
    location VARCHAR,
    url VARCHAR,
    posted_at VARCHAR,
    raw JSON
);

-- Derived by dedup from places_raw + jobs. Rebuilt on every source run.
CREATE TABLE IF NOT EXISTS companies (
    company_id VARCHAR PRIMARY KEY,
    name VARCHAR,
    name_norm VARCHAR,
    domain VARCHAR,
    phone VARCHAR,
    address VARCHAR,
    city VARCHAR,
    state VARCHAR,
    postal_code VARCHAR,
    category VARCHAR,
    rating DOUBLE,
    review_count INTEGER,
    place_ids VARCHAR[],
    hiring_titles VARCHAR[],
    hiring_urls VARCHAR[]
);
"""


def db_path(campaign: str, pilot: bool, data_dir: Path | None = None) -> Path:
    return (data_dir or DATA_DIR) / (f"{campaign}.pilot.duckdb" if pilot else f"{campaign}.duckdb")


def connect(path: Path) -> duckdb.DuckDBPyConnection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute(SCHEMA)
    return con


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def start_run(con, stage: str, campaign: str, pilot: bool, est_usd: float | None) -> str:
    run_id = f"{stage}-{now():%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
    con.execute(
        "INSERT INTO runs (run_id, stage, campaign, pilot, started_at, status, est_usd) "
        "VALUES (?, ?, ?, ?, ?, 'running', ?)",
        [run_id, stage, campaign, pilot, now(), est_usd],
    )
    return run_id


def finish_run(
    con, run_id: str, status: str, counts: dict, spent_usd: float, error: str | None = None
) -> None:
    con.execute(
        "UPDATE runs SET finished_at = ?, status = ?, counts = ?, spent_usd = ?, error = ? "
        "WHERE run_id = ?",
        [now(), status, json.dumps(counts), spent_usd, error, run_id],
    )


def finished_searches(con) -> set[str]:
    return {row[0] for row in con.execute("SELECT search_key FROM searches").fetchall()}
