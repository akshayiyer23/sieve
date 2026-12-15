# sieve results

_Stages 1-5 measured on the first full campaign run (2026-12-14). Enrichment, accuracy and
the holdout are not measured yet and stay TBD. Nothing is estimated. The companies and people
in real runs stay in the gitignored `data/` and `out/` folders; this file shows aggregates
only._

## Method

- **Labels:** TBD companies (target 50: 10 definite yes, 10 definite no, 30 unsure), labeled
  great / okay / bad by hand from the rubric alone, before looking at any scores.
- **Tuning:** only by editing the points table, never the labels.
- **Holdout:** TBD companies, run once with the points table frozen.
- **Run:** 2026-12-14, first client campaign (HVAC, 12 towns in NJ and NYC), full run, stages 1-5.

## Funnel

| Step | Companies |
|---|---|
| Sourced (Google Maps places) | 310 |
| After dedup | 304 |
| With a website | 190 |
| Scraped (ok or thin) | 176 |
| Passed filter | 110 |
| Scored | 110 |
| Qualified (at or above threshold 65) | 30 |
| Enriched | TBD |
| Enrichments avoided | TBD |

## Cost

| Item | Value |
|---|---|
| Claude | $2.9289 (classify $2.8552 for 110, summaries $0.0729 for 176, filter $0.0008 for 7) |
| Apify | $3.5529 (estimate was $5.76) |
| Apollo credits | TBD (stage 7 not built) |
| Cost per qualified company | $0.216 ($6.4818 / 30), before enrichment |

## Quote check

| Metric | Value |
|---|---|
| Quotes returned (model answered yes) | 205 |
| Quotes dropped (not found in evidence) | 3 |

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
