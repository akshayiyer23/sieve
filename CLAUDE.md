# sieve

**Score every company against your ICP before you pay to enrich it, then output a cited,
sequencer-ready list.**

Most teams enrich first and qualify second, which pays for contacts they were always going to
drop. sieve qualifies first and enriches last. The order is the product.

## Core design rule: Claude gathers facts, code does the math

Claude never decides a company's score.
- Plain data gives exact facts: review count, rating, job posts.
- Regex matches on the website are evidence, never answers. Each is stored with its text and
  URL and passed to Claude as a pointer. The pilot showed why: a site listing 8:00am-4:30pm
  office hours also said "24/7 Emergency Service Available".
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
3. **Scrape + summarize** (`sieve scrape`).
   - Async httpx fetch of the homepage plus up to 3 same-site pages picked by `page_hints`
     (path segment or link text starts with the hint, shortest path first). One retry on a
     timeout, connection error, 429 or 5xx. robots.txt is respected. Pages that redirect to
     another site are dropped. Plain text via selectolax's Lexbor parser
     (`selectolax.lexbor.LexborHTMLParser`; the old Modest parser fails to import in 1.0).
   - Regex facts, no model: `has_24_7`, `sells_emergency`, `answering_vendor`,
     `franchise_name`, `online_booking`. Each keeps its matched text and URL in the `facts`
     table. **They are evidence for stage 5, never a final answer or a score.**
   - A cheap model writes a short factual summary from the scraped text only, with thinking
     disabled. A Claude budget checks a worst-case cost before every call and logs the real
     cost from token usage after it.
   - Sites already read are skipped, so re-runs are free. Failed sites are retried.
   - A site with no page text gets no summary call. A summary that refuses ("I can't write a
     summary...") is not stored. Both are marked in `scrapes.summary_skipped` and never sent to
     classify; stage 5 sets `needs_review` with reason `empty_scrape`, and the report counts them.
4. **Cheap filter** (`sieve filter`, `--show` prints every decision).
   - Free rules run first, on data fields only: no website, `min_reviews`, the Google Maps
     `categoryName` allowlist, excluded name patterns (whole words), a franchise brand in the
     name, and `allowed_states` (Maps sends "New Jersey"; code maps it to "NJ").
   - `allow_if_mentions` (e.g. Plumber): kept by rule if the *name* mentions a term; sent to the
     model if only the site text does (possibly a mixed business); rejected if neither does.
   - **The franchise rule matches brand names against the business name only**; a brand found
     in site text is stage 5 evidence.
   - Every rule runs; the reason lists each one that fired, and `rule` is the first.
   - **Website vs listing:** a read site matches its Google Maps listing if the listing's phone
     is on it, or its distinctive name words plus the listing's town, ZIP or state are. If not,
     Haiku looks (it sees the start of the site text). A clear mismatch (another business or
     town) is rejected as `website_mismatch` with the reason "website doesn't match listing".
   - Scrape `failed` or not yet scraped -> `retry`, never rejected. Scrape `blocked`
     (robots.txt or 401/403) -> rejected, since it can't be read.
   - Haiku decides only what the rules can't (no category, site-only mention, unknown state),
     from the stage 3 summary + category, via structured output (`messages.parse`). One-sentence
     reason, spend logged, LLM cap checked before each call. A failed call is `retry`.
   - Stored in `filter_decisions`: decision (pass | rejected | retry), stage (rules | model),
     rule, reason. Rules are recomputed each run (free); model decisions are reused.
   - `rules_fired` keeps every rejecting rule. After each run, `sieve filter` prints every
     rejected Google Maps category with its count and how many were rejected for the category
     alone, so real categories missing from the allowlist stand out. Check it after the full run.
5. **Classify + score** (`sieve score`).
   - a. The strong model answers the rubric questions as `yes` / `no` / `no_evidence`, plus a
     quote and URL for every `yes` and a one-sentence summary. It uses **structured outputs**
     (a pydantic schema built from the rubric's `### question` headings), because forced
     `tool_choice` returns a 400 on Claude Sonnet 5.5. The call is `messages.create()` with
     `output_config.format` (`anthropic.transform_schema`), validated in code: `messages.parse()`
     raises on a reply cut off at max_tokens, which would lose the token usage and the spend log.
     Sonnet keeps adaptive thinking at effort `medium`; Haiku calls disable thinking.
   - **Prompt caching:** the classify system prompt (preamble + rubric, ~3,950 tokens) carries
     `cache_control`. The first call runs alone to write the cache; the rest read it. Cost
     counts cache writes at 1.25x and reads at 0.1x. Measured: $0.0265 -> $0.0189 per company.
   - Evidence in the prompt: page text with URLs (`<page url>`), review texts (`<review url>`),
     embed URLs found in HTML (quotable), plus context that is not quotable: the stage 3
     summary, Google Maps opening hours, and job posts with dates. Regex matches are labeled
     as pointers, not answers.
   - A company with a `classifications` row for the current rubric (`rubric_sha`) is never
     sent again. Editing the rubric makes earlier rows stale: they're classified again and
     never scored meanwhile. Scores are recomputed from
     stored answers on every run (free), so a points-table change needs no new calls.
   - The prompt includes the stage 3 regex matches (text + URL) as pointers. The phone and
     booking signals are rubric questions, not regex:
     - `phone_answered_24_7`: reachable around the clock ("on call 24/7", "24/7 emergency
       response", "technicians on call no matter the time"). Listed office hours that end
       before ~6pm (or no weekend hours) make it `no`, even next to a "24/7 emergency service"
       line. The reason notes office hours. Earns no points on its own.
     - `after_hours_gap` (+15): yes ONLY with evidence of limited coverage: listed hours that
       end before ~6pm or no weekend hours while selling emergency service, or a review saying
       they couldn't be reached after hours. Advertising emergency service alone is not a gap.
       An answering service covering after hours makes it `no` (no double-counting).
     - `missed_call_reviews` (+20): a call or message went unanswered or unreturned.
       Technician no-shows, late arrivals or bad work don't count.
     - `true_online_booking`: customers pick a time slot themselves online. A callback or
       contact form does not count. `phone_only_booking` (+10) is earned when the answer is
       `no` (`no_evidence` earns 0).
     - `uses_ai_receptionist` is a disqualifier. `uses_human_answering_service` (+15) is a
       timing signal: the company already pays for call coverage, a replacement opportunity.
       When it's unclear whether people or AI answer, the answer is the human one.
     - **Settling (code):** when both are yes and the `phone_answered_24_7` quote doesn't say
       calls or phones are answered (`review_if_quote_matches`), the listed early hours win:
       phone becomes `no` and the gap keeps its points, with no review flag.
     - `points.exclusive`: `[uses_human_answering_service, after_hours_gap]` scores once.
     - **Contradiction rule:** if `phone_answered_24_7` = yes AND `after_hours_gap` = yes,
       code gives 0 for `after_hours_gap` and sets `needs_review = true` with the reason
       "contradiction: 24/7 answered vs after-hours gap". The report counts `needs_review` rows.
   - b. **The quote check.** Code checks every quote against that company's scraped text and
     review texts (and embed URLs), after normalizing whitespace, curly vs straight quotes and
     case. A `yes` whose quote isn't found, has no quote, or is under 2 words becomes
     `no_evidence`. A quote found at another URL keeps its yes, with the URL corrected. Count
     dropped quotes per company and in total.
   - `points.quote_patterns`: a regex a yes quote from a page must match, so the quote is the
     evidence the rubric asks for (e.g. `after_hours_gap` needs listed hours or "leave a
     message"). Review quotes are exempt. A miss becomes `no_evidence`, counted as dropped.
   - c. Code computes the score. The score is fit + timing (capped); any disqualifier makes it 0.
     Store the breakdown, e.g.
     `residential +20 | 140 reviews +10 | hiring dispatcher +30 | missed-call review +20 = 80`.
   - **Hiring signal: only job posts dated within the last 60 days count**, even when Indeed
     says a post isn't expired (`isExpired: false`). The date is `postingDateParsed`. A post with
     no date doesn't count. The pilot found live posts from 9 and 21 months earlier.
   - Signals: data (`review_count_A_B`, `review_count_over_N`, `rating_X_Y_plus`,
     `hiring_phone_staff`, `outside_area`, `supply_or_school`), a rubric question (earned on a
     checked yes), or `points.answers` (e.g. `phone_only_booking: true_online_booking = no`).
     `points.conflicts` holds the contradiction rule; `points.labels` the breakdown text. An
     unknown signal is an error before any call.
   - d. The band comes from YAML thresholds: great, okay, bad, or `disqualified` (any
     disqualifier). Confidence, in code: the average of site (2+ pages = 1, 1 page or thin =
     0.5), review texts (5+ = 1, 1-4 = 0.5) and the share of questions answered yes/no after the
     quote check. 0.75+ high, 0.5+ medium, else low.
6. **Cut** (`sieve cut`). Keep the top `target_count` at or above `score_threshold`.
7. **Enrich** (`sieve enrich`), only now.
   - Apollo people search (0 credits) finds the owner / president / founder / GM at the kept
     domain. People match (1 credit) gets a verified email.
   - Every response is cached. The key is provider + endpoint + sha256 of normalized inputs,
     exact match only.
   - Enforce the credit cap. Log credits spent and enrichments avoided.
   - **Fallbacks** (`sieve enrich --fallback`), for kept companies only:
     - Website first, free: public emails and owner / founder names regex-matched in the pages
       stage 3 already read. Each keeps its word-for-word quote and URL, checked by code like a
       classify quote. Stored in `site_contacts` with source = website, never "verified".
       A name next to a year before 1980, or after another organization's word ("bank
       president"), is skipped.
     - Then Apollo search by domain alone (0 credits) where the title search found nobody and
       the site names no owner. Match only titles in `enrich.fallback_titles` (owner, GM,
       office manager, ops, ...), capped at `enrich.fallback_max_credits`.
   - `leads.csv` precedence: Apollo verified email, else website email, else phone only. Every
     row carries the Google Maps phone (E.164) and the contact's source, quote and URL.
   - `next_action`, from code: email / email (verify first) / call; a company not kept -> skip.
8. **Personalize + output** (`sieve export`, `sieve report`).
   - A cheap model writes one first line per company from its strongest verified signal (max
     20 words, no hype).
   - Review-based lines (e.g. missed calls) read like a template in a sequence, so each gets its
     own sentence structure (`STRUCTURES`, in turn) and must use one company detail (town,
     a service, years in business) that code finds in the town or stage 3 summary and in the
     line. No two such lines may open with the same three words. `--rewrite <signal>` writes
     one signal's lines again.
   - At most 3 of all lines may start with the same word (`MAX_SAME_FIRST_WORD`). `export`
     rewrites the lines past the cap (keeping the top-ranked ones), with openings from
     `OPENINGS`.
   - The report shows verified email / website email / phone only, credits per step, and two
     cost lines: the cost of this build (all logged spend) and the estimated cost to repeat
     the run (per item, only the last run that logged it).
   - Outputs: an Instantly-ready CSV and `report.md`. A Google Sheet export is planned, not built
     (`output.google_sheet` exists in the config but nothing reads it). The report
     covers the funnel (including stage 4 decided by rules vs model), enrichments avoided,
     dropped quotes, `needs_review` rows, total cost and cost per qualified company.

**`sieve eval --labels <csv>`** compares hand labels (great/okay/bad) to the computed bands.
- It reports accuracy, a confusion matrix, how many of each label the cut kept, and every miss
  with its breakdown (labeled bad but kept listed first). Labels match by website domain, else
  exact normalized name; disqualified counts as bad. Runs are stored in `eval_runs`.
- `--holdout` runs once with the points table frozen.
- Target: 50 labels (10 yes, 10 no, 30 unsure), all labeled before looking at any scores.
- `sieve labels --campaign <name>` writes `out/<name>/labels_blind.csv` (gitignored): 50
  scored companies at evenly spaced score ranks, shuffled, with name, website, Maps URL,
  rating, review count and an empty label. No score, band, answers or quotes.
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
  - Prompt caching (5-minute TTL): write 1.25x input price, read 0.1x; minimum cacheable
    prefix 512 tokens on Sonnet 5.5 and Haiku 5.5. `usage.input_tokens` is the uncached part;
    `cache_creation_input_tokens` and `cache_read_input_tokens` are separate (checked 2026-12-15).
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
  - Both endpoints take their parameters in the query string (checked 2026-12-15). Search
    returns `people[]` with `id`, `first_name`, `last_name_obfuscated`, `title`, `has_email`.
    Match by `id`; it charges 1 credit for email or demographics and 0 when
    `match_confidence` is "none". `email_status` values aren't documented; only "verified"
    counts as verified.
  - Rate limits: free plan 50/min, 200/hour, 600/day per endpoint group; paid plans higher.
    429 with `retry-after`.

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

## Site

`site/` is the landing page (Next.js, from the MIT ChatDeck template by ShadcnDeck; credit in
`site/LICENSE` and the footer), deployed to Vercel at https://sieve-dun.vercel.app from `site/`.
Numbers on it come from `docs/results.md`. Website quotes are word for word; review evidence is
paraphrased and labeled, never the review's text. Run the privacy grep on `site/` before deploying.

## Commands

```bash
uv sync
uv run pytest
uv run sieve --help
uv run sieve source --campaign example --pilot --dry-run   # plan + cost, calls nothing
uv run sieve source --campaign example --pilot             # asks before any paid call
uv run sieve scrape --campaign example --pilot             # read sites (free) + summaries
uv run sieve filter --campaign example --pilot --show      # rules, then the model if needed
uv run sieve score --campaign example --pilot --show       # classify, quote check, score
uv run sieve cut --campaign example --pilot                # keep the top target_count at the threshold
uv run sieve enrich --campaign example --pilot --dry-run   # Apollo plan and credits, calls nothing
uv run sieve enrich --campaign example --fallback --dry-run   # website lookup (free), then the open-search plan
uv run sieve export --campaign example --pilot             # first lines, leads.csv, report.md
uv run sieve export --campaign example --rewrite missed_call_reviews   # redo one signal's lines
uv run sieve labels --campaign example --pilot             # blind 50-company label sheet
uv run sieve eval --campaign example --labels out/example/labels_blind.csv   # matrix, kept by label, misses
```
