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
| Qualified (at or above threshold 65) | 14 (30 under the first rubric; see the build log) |
| Enriched | TBD |
| Enrichments avoided | TBD |

## Cost

| Item | Value |
|---|---|
| Claude | $5.3047 in all: two full classify passes (rubric changed), summaries $0.0729, filter $0.0031. Classify per company: $0.0265 uncached, $0.0189 with prompt caching |
| Apify | $3.5529 (estimate was $5.76) |
| Apollo credits | TBD (stage 7 not built) |
| Cost per qualified company | $0.633 ($8.8576 / 14), before enrichment, including the re-classification |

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
