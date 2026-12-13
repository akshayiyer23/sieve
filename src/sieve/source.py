"""Stage 1, source broad.

In: campaign config (or --from-csv). Out: raw companies, review texts and job posts in DuckDB.
Pulls every company in the target area from the Apify Google Maps actor, with no filtering at
the source, and tags companies with open job posts from the Apify Indeed actor by exact
normalized name match only. --pilot runs one town, one search term and about 10 places.
No logic yet.
"""
