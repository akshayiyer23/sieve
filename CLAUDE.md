# sieve

**Score every company against your ICP before you pay to enrich it, then output a cited,
sequencer-ready list.**

Most teams enrich first and qualify second, which pays for contacts they were always going to
drop. sieve qualifies first and enriches last. The order is the product.

## Core design rule: Claude gathers facts, code does the math

Claude never decides a company's score.
- Plain data gives exact facts: review count, rating, job posts, regex facts from the website.
- Claude only reads messy text and answers fixed yes/no questions. Each `yes` comes with a
  word-for-word quote and its URL.
- Code checks every quote against that company's own evidence, then computes the score from the
  points table in the campaign YAML.
- Every row shows its point breakdown. Scoring is tuned by editing the YAML, never the prompts.

This is the same approach as tripwire: the model classifies text, plain code computes the score.

## Hard rules

1. **NEVER call an enrichment provider (Apollo or any other) for a company that hasn't been
   scored and kept** by stage 6. `enrich` must refuse such rows, and a test must prove it.
2. **NEVER let a model output the final score**, band or confidence. Those come from code.
3. Keys live only in `.env`. Never in code, configs, tests, docs or commit messages.
4. Never commit real companies' or people's data. `data/`, `out/`, `labels/*.csv` (except
   `labels/example.csv`) and every campaign except `campaigns/example.*` are gitignored.
   Examples and fixtures are fake (`.example` domains). Private client names never appear in
   tracked files. Add a privacy test in stage 1 that loads every private campaign on disk and
   fails if its `client` or `name` appears in any file git tracks (as tripwire does).
5. Don't invent API fields, actor IDs, model IDs or prices. Verify them from official docs or
   mark them `# VERIFY`.

## The 8 stages

0. **Brief.** `campaigns/<name>.yaml` holds the ICP, area, target count, threshold, bands,
   points table, disqualifiers, models, spend caps and the pilot block.
   `campaigns/<name>.rubric.md` defines each yes/no question and disqualifier precisely and is
   sent verbatim to Claude.
1. **Source broad** (`sieve source`).
   - Apify Google Maps actor: every company in the target area.
   - Apify Indeed actor: tag companies with open job posts for the timing roles. Match job posts
     to companies by exact normalized name only.
   - Don't filter at the source, because every filter there removes companies we would have
     qualified. `--from-csv` is the manual fallback.
   - `sieve source` ends by running dedup (stage 2), so the run log records `raw_places` and
     `companies_after_dedup` separately.
   - Every paid command prints the dry run (planned calls + estimated cost) and asks for
     confirmation unless `--yes` is passed. `--dry-run` stops after the plan.
2. **Dedup.**
   - Normalize domains: strip `www`, and drop facebook / yelp / google / linkedin / angi and
     other directory links.
   - Normalize US phones to 10 digits.
   - Merge rows that share a domain or a phone. Exact matches only, never fuzzy.
3. **Scrape + summarize** (`sieve scrape` runs dedup, then this).
   - Async httpx fetch of the homepage plus up to 3 same-site pages. Plain text via selectolax.
   - Regex facts, no model: 24/7 / after-hours line, emergency service, answering-service
     vendor, franchise name, online booking.
   - A cheap model writes a short factual summary from the scraped text only.
4. **Cheap filter** (`sieve filter`). Free rules run first. A cheap model decides only what the
   rules can't. The output is pass/fail plus a reason. Disqualified is a first-class outcome.
5. **Classify + score** (`sieve score`).
   - a. The strong model answers the rubric questions as `yes` / `no` / `no_evidence`, plus a
     quote and URL for every `yes` and a one-sentence summary. It uses **structured outputs**
     (`client.messages.parse()` with a pydantic schema), because forced `tool_choice` returns a
     400 on Claude Sonnet 5.5.
   - b. **The quote check.** Code checks every quote against that company's scraped text and
     review texts. A `yes` whose quote isn't found becomes `no_evidence`. Count dropped quotes
     per company and in total.
   - c. Code computes the score. The score is fit + timing (capped); any disqualifier makes it 0.
     Store the breakdown, e.g.
     `residential +20 | 140 reviews +10 | hiring dispatcher +30 | missed-call review +20 = 80`.
   - **Hiring signal: only job posts dated within the last 60 days count**, even when Indeed
     says a post isn't expired (`isExpired: false`). The date is `postingDateParsed`. A post with
     no date doesn't count. The pilot found live posts from 9 and 21 months earlier.
   - d. The band comes from YAML thresholds. Confidence comes from evidence completeness, in code.
6. **Cut** (`sieve cut`). Keep the top `target_count` at or above `score_threshold`.
7. **Enrich** (`sieve enrich`), only now.
   - Apollo people search (0 credits) finds the owner / president / founder / GM at the kept
     domain. People match (1 credit) gets a verified email.
   - Every response is cached. The key is provider + endpoint + sha256 of normalized inputs,
     exact match only.
   - Enforce the credit cap. Log credits spent and enrichments avoided.
8. **Personalize + output** (`sieve export`, `sieve report`).
   - A cheap model writes one first line per company from its strongest verified signal (max
     20 words, no hype).
   - Outputs: an Instantly-ready CSV, an optional Google Sheet, and `report.md`. The report
     covers the funnel, enrichments avoided, dropped quotes, total cost and cost per qualified
     company.

**`sieve eval --labels <csv>`** compares hand labels (great/okay/bad) to the computed bands.
- It reports accuracy, a confusion matrix, and every miss with its breakdown.
- `--holdout` runs once with the points table frozen.
- Target: 50 labels (10 yes, 10 no, 30 unsure), all labeled before looking at any scores.
- Tune by editing the points table only, never the labels.

`sieve run` runs every stage in order and resumes where the last run stopped (DuckDB, one file
per campaign in `data/`).

## Pilot mode (required from stage 1)

Every command takes `--pilot`.
- It runs the `pilot:` block of the campaign: 1 town, 1 search term, about 10 places, about 10
  reviews each, 1 job query, at most a few Apollo credits, with a $0.60 Apify cap (the Google
  Maps actor won't start a run capped below $0.50). The first real pilot spent $0.15.
- Stage 1 must support it.
- Every stage must run end to end on pilot data, with sample output shown, before any full
  run (about $8 of Apify for the first campaign).

## References: what we take from each

- **Rowbound** (Elias Stråvik): Google Sheets as the human review interface. A dry run that lists
  every planned paid call before anything runs. Skip cells that already have values, so re-runs
  pay only for what's empty.
- **Stockpile** (Elias Stråvik): the enrichment cache, as described in stage 7. Normalize email
  case, phone format and URL shape before hashing. Optional expiry.
- **LeadFit** (Julian Ross): the rubric lives in markdown and is sent verbatim. Output fields:
  `signals_matched`, `disqualifiers`, `confidence`. Disqualified is a first-class tier. A cheap
  model pre-screens and a stronger model does the main pass. *Difference:* LeadFit lets the
  model pick the score; sieve computes it in code.
- **Apify "Domain Lead Scoring and ICP Enrichment"** actor: the per-company output shape
  (`fitScore`, `fitBand`, `reasons`, `disqualifiers`, `evidencePages`, `confidence`,
  `suggestedNextAction`). Thin or blocked websites give low confidence.
- **gtm-pipeline** (open-source GTM directory): a run ledger per stage (provider, counts,
  credits estimated and spent, warnings), gates before paid enrichment, failures reported rather
  than silently filtered. *Difference:* it sources people before qualifying; sieve qualifies the
  company before any people lookup.
- **Cold Outbound Skills / Apollo Operator:** targeting, list building and deliverability
  practice for the first line and the export.
- **Zingg:** considered for dedup and not used. We keep exact domain/phone matching.

## What makes sieve different

1. Qualify BEFORE enrich, enforced by the pipeline order.
2. Every signal has an exact quote + URL, verified in code against the scraped text.
3. The score is computed in code from a points table, with a visible breakdown on every row.
   Claude classifies; it never scores.
4. An eval with a frozen holdout, plus a funnel report showing enrichments avoided and cost per
   qualified company.
5. A new client is one YAML file plus one rubric.

## Verified external facts (2026-12-12)

- **Models.**
  - `claude-haiku-5-5`: $0.10 / $0.50 per MTok, for prompts up to 100K tokens. Used for the
    filter, summary and personalize steps.
  - `claude-sonnet-5-5`: $2 / $10 per MTok. Used for classify.
  - Sonnet 5.5 rejects forced `tool_choice`, so stage 5 uses structured outputs.
- **Apify Google Maps:** `compass/crawler-google-places`.
  - Inputs: `searchStringsArray`, `locationQuery`, `maxCrawledPlacesPerSearch`, `maxReviews`,
    `reviewsSort`, `language`.
  - Outputs: `title`, `website`, `phone`, `address`, `city`, `state`, `postalCode`,
    `categoryName`, `totalScore`, `reviewsCount`, `placeId`, `permanentlyClosed`, and
    `reviews[].text / stars / publishedAtDate`. Review text contains literal `<br>` tags
    (converted to newlines when stored). `reviewsSort: newest` works (checked 2026-12-13).
  - Prices at the FREE tier (read live from the actor, per account tier): $0.004 per place,
    $0.002 per place for the details add-on (charged whenever reviews are scraped), $0.0005 per
    review, $0.00005 per actor start. Cheaper tiers pay less.
  - Won't start a run with `maxTotalChargeUsd` below $0.50 (`minimalMaxTotalChargeUsd`).
  - Actor start is charged once per GB of memory; the default is 4096 MB, so 4 events.
- **Apify Indeed:** `misceres/indeed-scraper`.
  - Inputs: `position`, `location`, `country`, `maxItemsPerSearch`.
  - Outputs (checked on a real run 2026-12-13): `positionName`, `company`, `location`, `url`,
    `id`, `postingDateParsed` (ISO date), `isExpired`, `description`. `postedAt` came back null.
  - $0.006 per job at the FREE tier. No actor start event.
- **Apify API.** `run-sync-get-dataset-items` has a 300s limit, so long runs start
  asynchronously and poll (`src/sieve/apify.py`). Pass `maxTotalChargeUsd` on every run.
- **Apollo** (header `x-api-key`):
  - `POST /api/v1/mixed_people/api_search`: 0 credits, no emails. Filters:
    `q_organization_domains_list[]`, `person_titles[]`, `person_seniorities[]`.
  - `POST /api/v1/people/match`: 1 credit per email, more for a phone, so keep
    `reveal_phone_number=false`. The response has `person.email` and `person.email_status`.
  - Rate limits: **VERIFY**.

## Definition of done (same bar as tripwire and doorman)

- Real measured numbers only. Every result is TBD until measured, never estimated.
- Tests for every stage, run against saved fixture responses (no network in tests).
- Spend caps on every paid API (Claude, Apify, Apollo), plus a dry run before any paid call.
- Keys only in `.env`.
- Never commit real people's or companies' data. Labels and outputs stay private; examples are
  fake.
- Plain, direct writing in code comments, docs and the README. No hype words.

## Workflow

- Build one stage at a time. After each stage:
  1. Run its tests (`uv run pytest`) and a `--pilot` run.
  2. Show Akshay sample output.
  3. Append "what broke and how we fixed it" to `docs/build-log.md`.
  4. Commit with a clear message.
- Build order after setup:
  1. Stages 1-2 (config models, DuckDB schema, run ledger, spend + dry run, `--pilot`, the
     privacy test).
  2. Stage 3.
  3. Stage 4.
  4. Stage 5 (classify, quote check, points).
  5. Stages 6-7.
  6. Stage 8.
  7. eval.

## Commands

```bash
uv sync
uv run pytest
uv run sieve --help
uv run sieve source --campaign example --pilot --dry-run   # plan + cost, calls nothing
uv run sieve source --campaign example --pilot             # asks before any paid call
```
