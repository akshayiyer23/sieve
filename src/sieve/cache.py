"""Enrichment cache.

Key: provider + endpoint + sha256 of normalized inputs (bare lowercase domain, lowercase email,
10-digit phone, lists sorted). Exact match only, never fuzzy. A cached response is returned
without calling the provider, so a re-run never pays twice. Optional expiry in days.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import timedelta

from sieve import db


def _norm(key: str, value):
    if isinstance(value, list):
        return sorted(_norm(key, v) for v in value)
    if isinstance(value, str):
        v = value.strip().lower()
        if "domain" in key:
            v = re.sub(r"^(https?://)?(www\.)?", "", v).rstrip("/")
        elif "phone" in key:
            v = re.sub(r"\D", "", v)[-10:]
        return v
    return value


def cache_key(provider: str, endpoint: str, params: dict) -> str:
    normalized = {k: _norm(k, v) for k, v in sorted(params.items())}
    digest = hashlib.sha256(json.dumps(normalized, sort_keys=True).encode()).hexdigest()
    return f"{provider}|{endpoint}|{digest}"


def get(con, provider: str, endpoint: str, params: dict, max_age_days: int | None = None) -> dict | None:
    row = con.execute("SELECT response, created_at FROM api_cache WHERE key = ?",
                      [cache_key(provider, endpoint, params)]).fetchone()
    if not row:
        return None
    if max_age_days is not None and row[1] < db.now() - timedelta(days=max_age_days):
        return None
    return json.loads(row[0])


def put(con, provider: str, endpoint: str, params: dict, response: dict) -> None:
    con.execute("INSERT OR REPLACE INTO api_cache VALUES (?, ?, ?, ?, ?, ?)",
                [cache_key(provider, endpoint, params), provider, endpoint, json.dumps(params),
                 json.dumps(response), db.now()])
