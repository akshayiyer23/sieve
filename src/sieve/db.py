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

-- Stage 3. One row per company whose website was read. A re-run skips ok, thin and blocked
-- rows (failed ones are retried) and only summarizes rows whose summary is still empty.
CREATE TABLE IF NOT EXISTS scrapes (
    company_id VARCHAR PRIMARY KEY,
    website VARCHAR NOT NULL,
    status VARCHAR NOT NULL,          -- ok | thin | blocked | failed
    pages INTEGER NOT NULL,
    chars INTEGER NOT NULL,
    error VARCHAR,
    scraped_at TIMESTAMP NOT NULL,
    summary VARCHAR,
    summary_model VARCHAR,
    summary_usd DOUBLE,
    summarized_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS pages (
    company_id VARCHAR NOT NULL,
    url VARCHAR NOT NULL,
    kind VARCHAR NOT NULL,            -- home, or the page hint that picked it
    status INTEGER,
    title VARCHAR,
    text VARCHAR,                     -- plain text, whitespace collapsed; quotes are checked here
    error VARCHAR,
    fetched_at TIMESTAMP NOT NULL,
    PRIMARY KEY (company_id, url)
);

-- Regex facts from stage 3, no model. Evidence for stage 5, never a final answer.
-- matched_text is verbatim from pages.text when found_in is 'text'; for 'html' it is the embed
-- URL (a widget script or iframe), which has no visible text.
CREATE TABLE IF NOT EXISTS facts (
    company_id VARCHAR NOT NULL,
    fact VARCHAR NOT NULL,            -- has_24_7 | sells_emergency | answering_vendor | franchise_name | online_booking
    value VARCHAR,                    -- the vendor, franchise or widget matched, when there is one
    matched_text VARCHAR NOT NULL,
    url VARCHAR NOT NULL,
    found_in VARCHAR NOT NULL         -- text | html
);

-- Stage 4. One row per company, rewritten on every filter run. Rule decisions are free to
-- recompute; a model decision (pass or rejected) is reused while the company still needs one.
CREATE TABLE IF NOT EXISTS filter_decisions (
    company_id VARCHAR PRIMARY KEY,
    decision VARCHAR NOT NULL,        -- pass | rejected | retry
    stage VARCHAR NOT NULL,           -- rules | model
    rule VARCHAR,                     -- the first rule that decided it, e.g. franchise_in_name
    reason VARCHAR NOT NULL,
    model VARCHAR,
    usd DOUBLE,
    run_id VARCHAR NOT NULL,
    decided_at TIMESTAMP NOT NULL
);
-- Added after the first pilot filter run, so older files get the column too.
ALTER TABLE filter_decisions ADD COLUMN IF NOT EXISTS rules_fired VARCHAR[];  -- every rejecting rule
ALTER TABLE filter_decisions ADD COLUMN IF NOT EXISTS question VARCHAR;       -- what the model was asked

-- Stage 5a. The model's raw answers, one row per company. A re-run never classifies a company
-- that already has a row for the current rubric; scores are recomputed from these rows for free.
CREATE TABLE IF NOT EXISTS classifications (
    company_id VARCHAR PRIMARY KEY,
    model VARCHAR NOT NULL,
    answers JSON NOT NULL,            -- {question: {answer, quote, url, reason}}, as the model gave them
    summary VARCHAR,
    usd DOUBLE,
    input_tokens INTEGER,
    output_tokens INTEGER,
    run_id VARCHAR NOT NULL,
    classified_at TIMESTAMP NOT NULL
);
-- sha256 of the rubric sent. A row from an older rubric is stale: it's classified again and
-- never scored. Added after the first stage 5 pilot, so older files get the column too.
ALTER TABLE classifications ADD COLUMN IF NOT EXISTS rubric_sha VARCHAR;
-- Stage 3: why a scraped site has no usable summary (empty_scrape | refusal). Never sent to classify.
ALTER TABLE scrapes ADD COLUMN IF NOT EXISTS summary_skipped VARCHAR;

-- Stage 5b-d. Checked answers, score, band and confidence, all computed in code.
CREATE TABLE IF NOT EXISTS scores (
    company_id VARCHAR PRIMARY KEY,
    answers JSON NOT NULL,            -- [{question, answer, quote, url, reason, model_answer, dropped}]
    dropped_quotes INTEGER NOT NULL,
    score INTEGER NOT NULL,
    fit INTEGER NOT NULL,
    timing INTEGER NOT NULL,
    band VARCHAR NOT NULL,            -- great | okay | bad | disqualified
    score_breakdown VARCHAR NOT NULL,
    signals VARCHAR[],
    disqualifiers VARCHAR[],
    confidence VARCHAR NOT NULL,      -- high | medium | low
    confidence_detail VARCHAR,
    needs_review BOOLEAN NOT NULL,
    review_reason VARCHAR,
    scored_at TIMESTAMP NOT NULL
);

-- Stage 6. Every scored company with its rank; only kept rows may be enriched.
CREATE TABLE IF NOT EXISTS cut_list (
    company_id VARCHAR PRIMARY KEY,
    rank INTEGER NOT NULL,
    score INTEGER NOT NULL,
    kept BOOLEAN NOT NULL,
    reason VARCHAR NOT NULL,
    cut_at TIMESTAMP NOT NULL
);

-- sieve eval. One row per run; a holdout runs once per labels file.
CREATE TABLE IF NOT EXISTS eval_runs (
    labels_sha VARCHAR NOT NULL,
    points_sha VARCHAR NOT NULL,
    holdout BOOLEAN NOT NULL,
    labeled INTEGER NOT NULL,
    accuracy DOUBLE,
    run_at TIMESTAMP NOT NULL
);

-- Stage 7. Every provider response, keyed by provider + endpoint + sha256 of normalized inputs.
CREATE TABLE IF NOT EXISTS api_cache (
    key VARCHAR PRIMARY KEY,
    provider VARCHAR NOT NULL,
    endpoint VARCHAR NOT NULL,
    request JSON NOT NULL,
    response JSON NOT NULL,
    created_at TIMESTAMP NOT NULL
);

-- Stage 7. One contact per kept company.
CREATE TABLE IF NOT EXISTS contacts (
    company_id VARCHAR PRIMARY KEY,
    status VARCHAR NOT NULL,          -- verified | unverified_email | no_email | no_person | error
    apollo_person_id VARCHAR,
    first_name VARCHAR,
    last_name VARCHAR,
    title VARCHAR,
    email VARCHAR,
    email_status VARCHAR,             -- as Apollo returns it; only "verified" counts as verified
    match_confidence VARCHAR,
    credits DOUBLE NOT NULL,          -- credits this company cost (0 when served from cache)
    run_id VARCHAR NOT NULL,
    enriched_at TIMESTAMP NOT NULL
);

-- Added with the open-search fallback: 'no_titles' once Apollo was searched by domain alone.
ALTER TABLE contacts ADD COLUMN IF NOT EXISTS fallback VARCHAR;

-- Stage 7, website fallback (free). Emails and owner names found in pages already read, each
-- with its word-for-word quote and URL, checked against the page. rank 0 is the best.
CREATE TABLE IF NOT EXISTS site_contacts (
    company_id VARCHAR NOT NULL,
    kind VARCHAR NOT NULL,            -- email | name
    value VARCHAR NOT NULL,
    title VARCHAR,                    -- owner, founder, ... for a name
    quote VARCHAR NOT NULL,
    url VARCHAR NOT NULL,
    rank INTEGER NOT NULL,
    found_at TIMESTAMP NOT NULL,
    PRIMARY KEY (company_id, kind, value)
);
CREATE TABLE IF NOT EXISTS site_lookups (
    company_id VARCHAR PRIMARY KEY,
    looked_up_at TIMESTAMP NOT NULL
);

-- Stage 8. One first line per kept company.
CREATE TABLE IF NOT EXISTS first_lines (
    company_id VARCHAR PRIMARY KEY,
    signal VARCHAR,
    line VARCHAR,                     -- empty if every attempt failed the code checks
    problem VARCHAR,                  -- why the last attempt was rejected, if it was
    model VARCHAR,
    usd DOUBLE,
    written_at TIMESTAMP NOT NULL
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
