"""Enrichment cache.

Key: provider + endpoint + sha256 of normalized inputs (lowercased email, 10-digit phone,
bare domain). Exact match only, never fuzzy, optional expiry. A re-run never pays twice.
No logic yet (stage 7).
"""
