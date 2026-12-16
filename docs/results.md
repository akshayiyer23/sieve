# sieve results

_Stages 1-8 measured on the first full campaign run (2026-12-14 to 2026-12-15). The first eval
on the tuning set ran 2026-12-16; the holdout is not measured yet and stays TBD. Nothing is estimated. The companies and people
in real runs stay in the gitignored `data/` and `out/` folders; this file shows aggregates
only._

## Method

- **Labels:** 50 companies from the scored set, picked at evenly spaced score ranks, labeled
  great / okay / bad by hand: 7 great, 30 okay, 13 bad. These are the tuning set, and the labels
  are not blind (the labeler built the pipeline and had seen its output), so read the
  tuning-set numbers as optimistic.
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
| Claude | $5.3606 in all: two full classify passes (rubric changed) plus 3 re-classified after the empty-scrape fix $5.2767, summaries $0.0729, first lines $0.0079, filter $0.0031. Classify per company: $0.0265 uncached, $0.0189 with prompt caching |
| Apify | $3.5529 (estimate was $5.76) |
| Apollo credits | 10: 9 from the title search, 1 from the open search (31 searches at 0 credits; cap 60) |
| Cost per qualified company | $0.446 ($8.9135 / 20), Apify + Claude, plus 10 Apollo credits in all |
| Cost per verified email | $1.486 ($8.9135 / 6), Apify + Claude, plus 10 Apollo credits in all |
| **Cost of this build** | $8.9135 + 10 Apollo credits (Claude $5.3606 includes a full re-classification and first-line rewrites) |
| **Estimated cost to repeat this run** | $6.0476 + 10 Apollo credits (Apify $3.5529, Claude $2.4947; the last run per item only). On the high side: 39 of the final classify calls ran before prompt caching |

## Quote check

| Metric | Value |
|---|---|
| Quotes returned (model answered yes) | 209 |
| Quotes dropped | 3 (1 not found in the evidence, 2 not the evidence the question needs) |

## Accuracy

| | Tuning set, before | Tuning set, after (optimistic) | **Holdout** |
|---|---|---|---|
| Exact-label match | 58% (29 / 50) | TBD | **TBD** |
| "Bad" companies kept by the cut | 0 of 13 | TBD | **TBD** |

"Before" means before any tuning against these labels. The rubric, points and band lines were
not changed after the labels came in.

## Confusion matrix (tuning set, before)

| Your label ↓ / sieve → | great | okay | bad |
|---|---|---|---|
| **great** | 1 | 4 | 2 |
| **okay** | 0 | 19 | 11 |
| **bad** | 0 | 4 | 9 |

Kept by the cut (top 20 at 60+): 4 of 7 great, 5 of 30 okay, 0 of 13 bad. The holdout matrix
stays TBD.

## Misses by cause (tuning set)

- **Band lines, not ranking (14 of 21).** Nearly every company earns the full 40 fit points, so
  scores bunch at 40, 50 and 65. 11 labeled okay scored exactly 40 (the okay band starts at
  45). 3 labeled great were kept at 65 (the great band starts at 75).
- **No question for it (4).** 4 labeled bad scored 50 (fit + no online booking) and were not
  kept. Nothing in the rubric asks whether the site is a lead-gen page or a real shop, or
  whether HVAC is the main business. v2 item.
- **Quote copied wrong (1).** A real after-hours gap (closes 4pm, closed weekends, sells
  24/7 emergency) was dropped because the model's quote repeated a label. The check worked as
  designed; the signal was lost.
- **Empty scrape (1).** The site returned no text, so only Maps data and reviews counted.
- **Other (1).** Labeled great with no gap in the evidence.

## Caveats

TBD.
