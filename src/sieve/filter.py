"""Stage 4, cheap filter.

In: scraped companies. Out: pass/fail plus a reason for every company.
Free rules first (no website, too few reviews, supply/wholesale/school names, answering vendor
found, franchise found, outside the area), then a cheap model decides only what the rules
cannot. Disqualified is a first-class outcome, stored with its reason. No logic yet.
"""
