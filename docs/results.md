# sieve results

_Stages 1-8 measured on the first full campaign run (2026-12-14 to 2026-12-15). Accuracy and
the holdout are not measured yet and stay TBD. Nothing is estimated. The companies and people
in real runs stay in the gitignored `data/` and `out/` folders; this file shows aggregates
only._

## Method

- **Labels:** TBD companies (target 50: 10 definite yes, 10 definite no, 30 unsure), labeled
  great / okay / bad by hand from the rubric alone, before looking at any scores.
- **Tuning:** only by editing the points table, never the labels.
- **Holdout:** TBD companies, run once with the points table frozen.
- **Run:** 2026-12-14 to 2026-12-15, first client campaign (HVAC, 12 towns in NJ and NYC), full run, stages 1-8.

## Funnel

| Step | Companies |
|---|---|
| Sourced (Google Maps places) | 310 |
| After dedup | 304 |
| With a website | 190 |
| Scraped (ok or thin) | 176 |
| Passed filter | 110 |
| Scored | 110 |
| Qualified (at or above threshold 60) | 20 |
| Kept and enriched (Apollo looked) | 20 |
| Verified email (Apollo) | 6 (30% of kept) |
| Website email, not verified (public address on their own site, quote + URL checked) | 5 |
| Phone only (Google Maps phone; every row has one) | 9 |
| Apollo had a person, email "unavailable" | 4 (3 by title search, 1 office manager by open search) |
| Apollo had nobody at the domain, even with no title filter | 10 |
| Enrichments avoided | 90 scored companies and 284 sourced companies never sent to Apollo |

## Cost

| Item | Value |
|---|---|
| Claude | $5.3101 in all: two full classify passes (rubric changed) $5.2287, summaries $0.0729, first lines $0.0054, filter $0.0031. Classify per company: $0.0265 uncached, $0.0189 with prompt caching |
| Apify | $3.5529 (estimate was $5.76) |
| Apollo credits | 10: 9 from the title search, 1 from the open search (31 searches at 0 credits; cap 60) |
| Cost per qualified company | $0.443 ($8.8655 / 20), Apify + Claude, plus 10 Apollo credits in all |
| Cost per verified email | $1.478 ($8.8655 / 6), Apify + Claude, plus 10 Apollo credits in all |
| **Cost of this build** | $8.8655 + 10 Apollo credits (Claude $5.3126 includes a full re-classification and first-line rewrites) |
| **Estimated cost to repeat this run** | $6.0530 + 10 Apollo credits (Apify $3.5529, Claude $2.5001; the last run per item only). On the high side: 39 of the final classify calls ran before prompt caching |

## Quote check

| Metric | Value |
|---|---|
| Quotes returned (model answered yes) | 209 |
| Quotes dropped | 3 (1 not found in the evidence, 2 not the evidence the question needs) |

## Accuracy

| | Tuning set, before | Tuning set, after (optimistic) | **Holdout** |
|---|---|---|---|
| Accuracy | TBD | TBD | **TBD** |

## Confusion matrix (holdout)

| Your label ↓ / sieve → | great | okay | bad |
|---|---|---|---|
| **great** | TBD | TBD | TBD |
| **okay** | TBD | TBD | TBD |
| **bad** | TBD | TBD | TBD |

## Misses by cause

TBD. Each miss with its point breakdown and the reason (missing evidence, wrong rule, wrong
label, thin website).

## Caveats

TBD.
