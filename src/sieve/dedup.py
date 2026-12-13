"""Stage 2, dedup.

In: raw companies. Out: one row per real company.
Normalizes domains (strip www, drop directory and social links such as facebook, yelp, google,
linkedin, angi) and US phones (10 digits), then merges rows sharing a domain or a phone.
Exact matches only, no fuzzy identity guessing. No logic yet.
"""
