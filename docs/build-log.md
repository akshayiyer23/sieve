# Build log

Every bug, surprise, and fix, in order. This feeds the README's known gaps and "A trade-off I
chose".

Format: **what happened** → **why** → **fix** → **lesson**.

---

## Setup (2026-12-12)

Repo, skeleton, CLAUDE.md, campaign configs and rubrics. No stage logic yet.

### 1. Forced tool use is rejected by the classifier model
- **What:** The plan was forced tool use (`tool_choice` set to one tool) for the stage 5 JSON.
  Anthropic's docs say `tool_choice` `any` / `tool` returns a 400 on Claude Sonnet 5.5.
- **Fix:** Stage 5 will use structured outputs (`client.messages.parse()` with a pydantic
  schema). The response is still forced to match the schema.
- **Lesson:** Check API behavior per model before designing around it.

### 2. The first full run would have broken its own Apify cap
- **What:** At the official prices (about $1.50 per 1,000 places and $0.50 per 1,000 reviews
  for Google Maps, about $3 per 1,000 Indeed jobs), 12 towns × 2 terms × 30 places with 15
  reviews each plus 150 jobs comes to about $6.90. The cap was $5.00.
- **Fix:** The cap is now $8.00, and every actor run will also pass Apify's
  `maxTotalChargeUsd` as a hard stop.
- **Lesson:** Price the full run from the config before the first paid call. The dry run
  will do this.

### 3. The Indeed actor's README is out of date
- **What:** The README sample uses `maxItems`. The current input schema uses
  `maxItemsPerSearch`, and the only output example is from 2023.
- **Fix:** The config keeps a total (`max_items: 150`) and splits it per search in code. The
  output fields are marked `# VERIFY` until a pilot run shows real output.

### 4. Apollo's people search costs nothing but returns no emails
- **What:** `mixed_people/api_search` uses 0 credits and returns no emails, only a
  `has_email` flag. Emails come from `people/match` at 1 credit each.
- **Fix:** Stage 7 searches first for free and pays for a match only on kept companies with a
  matching title.

### 5. Client config kept private
- The first client's campaign files are gitignored. Only `campaigns/example.*` is public.
  A privacy test, which fails if a private campaign's client name appears in any tracked file,
  is planned for stage 1.

### 6. Pilot mode added before any stage exists
- Every command takes `--pilot`: one town, one search term, about 10 places, about $0.50.
  Stage 1 must support it, so every later stage can be tested end to end cheaply before the
  full run.

## 2026-12-13: stages 1-2 (source + dedup) and the first pilot

Built the config models, the DuckDB schema and run log, spend caps with a dry run, the async
Apify client, `--from-csv`, dedup and job tagging. Then ran the pilot (one town, one search
term, 10 places, one Indeed query). The pilot spent **$0.1517** in total: $0.0600 on Indeed
and $0.0917 on Google Maps.

Funnel from the pilot: 10 raw places, 10 companies after dedup (0 merged), 5 with a usable
domain, 10 job posts, 1 company tagged as hiring.

### 1. `at` is a reserved word in DuckDB
- **What:** The spend table had a column named `at`, and the schema failed to parse.
- **Fix:** Renamed it to `logged_at`.

### 2. The Indeed actor has no actor-start event
- **What:** The plan priced an `apify-actor-start` event for every run. The Indeed actor
  doesn't list one, so pricing refused the plan.
- **Fix:** Apify's own `apify-*` events count as $0 when an actor doesn't list them. Any other
  unknown event still raises an error instead of being guessed.

### 3. Real prices were higher than the published "from" prices
- **What:** The setup estimate used the cheapest tier's prices. At this account's tier (FREE),
  a place costs $0.004, not $0.0015. Scraping reviews also adds a $0.002 per-place
  place-details charge. The full run is estimated at $10.62, over the $8 cap.
- **Fix:** Prices are read live from each actor for the account's tier. The dry run refuses
  the full run until the config or the cap changes. That decision is still open.
- **Lesson:** Price from the live price list for the account's tier, never from a marketing page.

### 4. The Google Maps run was refused at start, then dedup crashed on nothing
- **What:**
  - The cap was split across runs in proportion to their estimates, which gave Maps $0.324.
  - Apify refused to start the run: `max-total-charge-usd-below-minimum`. This actor won't
    start with a cap below $0.50. Nothing was charged.
  - Dedup then called `executemany` on an empty list and crashed. The crash hid the Maps error
    and left the run log saying `running`.
- **Fix:**
  - Pricing reads `pricingInfos[-1].minimalMaxTotalChargeUsd`, and every run's cap is at least
    that minimum. If the minimums don't fit the budget, the dry run refuses the plan.
  - Dedup handles zero companies.
  - A run that crashes is marked `failed` along with what it spent.
  - The pilot cap went from $0.50 to $0.60, because the Maps minimum plus one Indeed run needs
    $0.56.
- **Lesson:** A spend cap can be too small for a provider to accept. Read the provider's
  minimum along with its prices.

### 5. Indeed's `postedAt` is always null
- **What:** The fields came from a 2023 sample and were marked `# VERIFY`. On the real run,
  `positionName`, `company`, `location`, `url` and `id` matched. `postedAt` was null on all 10
  jobs; the date is in `postingDateParsed`.
- **Fix:** sieve now reads `postingDateParsed`. The 10 stored jobs were re-parsed from their
  raw JSON, so they didn't need to be fetched again.
- **Lesson:** `# VERIFY` notes need a real run, not a sample from the README.

### 6. "Not expired" doesn't mean recent
- **What:** Indeed marked every post `isExpired: false`, but two were 9 and 21 months old. The
  one company tagged as hiring had a post from 2026-02-28.
- **Fix (stage 5):** Only job posts dated within the last 60 days count as a hiring signal.
  Recorded in CLAUDE.md.

### 7. Small data fixes from the real output
- **Possessive names split in two:** normalization turned "Smith's" into "smith s", and
  Indeed sometimes sends it escaped as "Smith\'s". Apostrophes, escaped or not, are now
  removed, giving "smiths".
- **`<br>` tags in reviews:** review texts contain literal `<br>` tags, which the stage 5 quote
  check would trip over. They become newlines when stored.
- **Start events:** Apify charges `apify-actor-start` once per GB of run memory. Maps runs at
  4096 MB by default, so that's 4 events, not 1. The estimate now reads the actor's default
  memory.
- **Estimate vs actual for Maps:** estimated $0.110, charged $0.0917. 63 reviews came back, not
  100, because most places have fewer than 10 reviews.

### 8. Dedup and confirmation moved into `source`
- `sieve source` ends by running dedup, so the run log records raw and deduped counts
  separately.
- Every paid command prints the dry run and asks for a yes unless `--yes` is passed.
