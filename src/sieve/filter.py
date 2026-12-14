"""Stage 4, cheap filter.

In: scraped companies. Out: pass/fail plus a reason for every company.
Free rules first, on data fields only (no website, too few reviews, Google Maps category,
excluded names, a franchise brand in the business name, outside the area). Regex matches on the
website are never a rule; they go to stage 5 as evidence. Then a cheap model decides only what
the rules cannot. Disqualified is a first-class outcome, stored with its reason. No logic yet.
"""
