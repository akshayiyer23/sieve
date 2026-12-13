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
