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

## 2026-12-13: stage 3 (scrape + summary) and the pilot

Built `sieve scrape`. It reads the homepage plus up to 3 same-site pages picked by
`page_hints`, respects robots.txt, extracts five regex facts with their matched text and URL,
and has Haiku write a summary from the scraped text only. Everything is stored in DuckDB, and
sites already read are skipped.

Pilot results: 10 companies, 5 with a website. 4 sites were read (13 pages) and 1 failed. 4
summaries cost **$0.0018** in total (1,292 to 5,046 input tokens and 146 to 189 output
tokens each), against an upper-bound estimate of $0.0038. Reading websites is free.

Config changes made before this stage:
- The full run uses one search term instead of two. The new estimate is **$5.76** of the $8
  cap (12 Maps runs at about $0.405 each plus 6 Indeed runs at $0.15). Not run yet.
- A heating-oil brand was added to the franchise list.
- A Google Maps `categoryName` allowlist was added, plus name excludes for duct, dryer vent
  and chimney. Both run in the stage 4 rule filter, not at the source.

### 1. selectolax 1.0 dropped the old parser
- **What:** `from selectolax.parser import HTMLParser` raised ImportError. The Modest parser
  is gone in 1.0.
- **Fix:** Use `selectolax.lexbor.LexborHTMLParser`.

### 2. Inline tags split "24/7"
- **What:** Joining text nodes with a space turned `24<span>/7</span>` into "24 /7", so the
  regex missed it.
- **Fix:** Insert a space before block-level tags only, then join text with no separator.

### 3. A bare domain gave a 404
- **What:** httpx doesn't add a trailing "/" to `https://example.example`, and some servers
  404 on the empty path.
- **Fix:** Start URLs always end in "/" at the root.

### 4. The "about" hint picked a blog post
- **What:** Substring matching sent "about" to a heating-oil blog post with "about" in its
  slug, instead of the About page.
- **Fix:** A hint matches when a path segment or the link text starts with it. Among matches,
  the shortest path wins.

### 5. A careers link left the site
- **What:** One company's careers page redirected to a third-party job board, and that
  board's text was stored as the company's own.
- **Fix:** Pages that redirect off-site are recorded with "redirected off-site to <host>" and
  empty text.

### 6. One site failed the TLS handshake
- **What:** One pilot site failed every request. curl and openssl fail on it too, so the site
  itself is broken, not sieve.
- **Fix:** None needed. It's stored as `failed` and retried on the next run. A company we
  can't read gets low confidence, not a guess.

### 7. Regex can't tell a staffed phone from an emergency offer
- **What:**
  - One pilot company lists "Hours 8:00am-4:30pm Weekdays" in the same block as "24/7
    Emergency Service Available". The `has_24_7` regex matched. A score built on that match
    would have said the phone is answered 24/7, so `emergency_without_24_7` would not fire.
    The page says the office closes at 4:30pm, which is the exact gap the offer targets.
    Regex alone would have scored this company wrong.
  - `online_booking` matched "schedule an appointment" on a callback form and a nav link.
  - `franchise_name` matched "Service Experts" in a duct cleaner's tagline ("your ... service
    experts"), not the brand.
- **Fix:**
  - Regex matches are stored as evidence with text and URL, and are never a final answer.
  - Three rubric questions replace the regex signals: `phone_answered_24_7` (no points;
    notes office hours), `after_hours_gap` (+15, replaces `emergency_without_24_7`) and
    `true_online_booking` (a `no` earns `phone_only_booking` +10; a callback or contact form
    doesn't count as booking). The stage 5 model gets the regex matches as pointers.
  - The stage 4 franchise rule matches brand names against the business name only. Brands
    found in site text are stage 5 evidence.
- **Lesson:** Regex finds where to look. Reading the sentence around the match is the model's
  job, and the quote check keeps it honest.

## 2026-12-14: stage 4 (cheap filter) and the pilot

Built `sieve filter`. Free rules run first, on data fields only. Haiku is called only for
what the rules can't settle, using the stage 3 summary and the category. Every decision is
stored with its stage (rules or model), the first rule that fired, and a reason listing every
rule that fired.

Pilot results, all 10 companies decided by free rules, with **0 model calls and $0.00 spent**:
- **2 pass.** Both are independent HVAC contractors, one with 30 reviews and one with 176.
- **1 retry.** This is the plumbing-and-heating company whose site fails the TLS handshake.
  It's a Plumber on Google Maps, and "Heating" in its name keeps it under the plumber rule.
- **7 rejected:**
  - 5 have no website.
  - 1 is a regional heating-oil brand (franchise brand in the name; its category,
    "Heating oil supplier", isn't on the allowlist either).
  - 1 is a dryer-vent cleaner (category "Dryer vent cleaning service").

Also decided for stage 5, recorded in CLAUDE.md: if the model answers yes to both
`phone_answered_24_7` and `after_hours_gap`, code gives 0 for the gap and flags the row
`needs_review`.

### 1. Google Maps sends full state names
- **What:** The config lists `allowed_states: [NJ, NY]`, but every pilot row has
  `state: "New Jersey"`. A plain comparison would have rejected all 10 companies as outside
  the area.
- **Fix:** Full state names are mapped to their codes. An empty state can't be settled by a
  rule, so it goes to the model.

### 2. The dryer-vent cleaner was caught by its category, not its name
- **What:** Its name contains "Dryer" but not "dryer vent", the excluded pattern, so the name
  rule didn't fire. The category rule rejected it instead.
- **Fix:** None needed: the category rule is the backstop for names that don't say what the
  business does. This is why every rule runs and the reason lists each one that fired.

### 3. When "mentions heating" isn't enough
- **What:** The Plumber rule allows a plumber if the name or the site mentions HVAC or
  heating. A site can mention heating once in a plumbing-only business.
- **Fix:**
  - A plumber whose *name* mentions a term passes by rule.
  - One whose *site* mentions it, but not its name, goes to the model as a possible mixed
    business.
  - One where neither mentions it is rejected.
  - None of the pilot companies needed the model.

### 4. A site that blocks reading is rejected; a site that fails is retried
- **What:** A failed scrape (timeout, TLS) may work next time. A site blocked by robots.txt
  or 401/403 won't, and stage 5 can't score a company with no evidence.
- **Fix:** `failed` or not yet scraped becomes `retry`. `blocked` is rejected, with that reason.

### 5. A category the allowlist might be missing
- **What:** One rejected company (it also has no website) is listed as "Air conditioning
  repair service", which isn't on the allowlist. A real HVAC company with a website could
  carry that category.
- **Fix:** Added it to the allowlist, along with "Furnace repair service" and "Heat pump
  supplier". `sieve filter` now prints every rejected category with its count, including how
  many companies were rejected for the category alone, so missing categories show up after the
  full run.

## 2026-12-14: stage 5 (classify + quote check + score) and the pilot

Built `sieve score`:
- Sonnet answers the rubric's 8 questions through structured outputs. The evidence is the
  page text, review texts, regex matches (labeled as pointers), the stage 3 summary, Google
  Maps opening hours and job posts with dates.
- Code checks every quote, then computes score, band and confidence from the points table.

Pilot: 2 companies passed stage 4, and both were classified.
- **Cost: $0.0747 measured** (12,896 + 16,939 input tokens, 742 + 765 output tokens),
  against an upper bound of $0.2999.
- A re-run classified nothing and cost $0.
- Total Claude spend on the pilot so far is $0.0766. Apify is $0.1517.

| Company | Score | Band | Confidence | Needs review | Dropped quotes |
|---|---|---|---|---|---|
| Independent HVAC contractor, 30 reviews | 65 | okay | high (4 pages, 10 reviews, 7/8 answered) | no | 0 |
| Family-run plumbing/heating/AC company, 176 reviews | 0 | disqualified | high (4 pages, 10 reviews, 8/8 answered) | no | 0 |

Breakdowns:
- `residential +20 | 30 reviews +10 | rating 4.4 +10 | after-hours gap +15 | no online booking +10 = 65`
- `answering service -> 0 = 0`

### 1. A review disqualified the company the regex example was about
- **What:** This is the company from stage 3 that closes at 4:30pm but advertises 24/7
  emergency service. The model answered `after_hours_gap: yes`, quoting "Plus, we offer 24
  hour emergency service." It also found a review in which a customer says an answering
  service took their after-hours call. Under the rubric that's `uses_answering_service: yes`,
  so the company is disqualified. The quote check found the quote in the review text.
- **Why it matters:** Regex alone would have scored this company as a strong after-hours
  gap. The company already pays someone to answer after hours, so it's a weak lead for an
  AI receptionist pitch.
- **Open:** An answering service can still be a fit for replacement. For now, any mention
  disqualifies. Changing that is a points-table edit (move `uses_answering_service` out of
  `disqualifiers`), not a prompt change.

### 2. Google Maps hours disagree with the website
- **What:** The same company is listed on Google Maps as "Open 24 hours" every day. Its
  website says 8:00am-4:30pm on weekdays.
- **Fix:** Maps hours go in the prompt as context the model can't quote, so they can't
  produce a "yes" on their own. The model answered `phone_answered_24_7: no` from the
  website text. The other company has no office hours on its site and Maps also says "Open 24
  hours", so it got `no_evidence`.

### 3. `messages.parse()` can lose the spend record
- **What:** `parse()` raises if the reply doesn't validate, for example when it's cut off at
  max_tokens. The response is lost with the exception, including its token usage, so a paid
  call couldn't be logged.
- **Fix:** Calls use `messages.create()` with `output_config.format` (the same structured
  outputs, with the schema from `anthropic.transform_schema`) and validate in code. An invalid
  reply is logged with its cost and retried on the next run. Stage 4's Haiku call uses the
  same path. It hasn't made a live call yet, because no pilot company needed the model.

### 4. The 60-day rule removed the pilot's only hiring signal
- The plumbing/heating/AC company's dispatcher post is dated 2026-02-28, 289 days before
  scoring, so it earns no hiring points. Indeed marked it not expired. The rule worked as
  intended. This company was disqualified anyway.

### 5. Choices made in code
- Disqualified is its own band (`disqualified`), not `bad`, so the report can separate "not a
  fit" from "weak fit".
- A quote under 2 words is dropped, because a one-word quote would match almost any page.
  Embed URLs are the exception.
- A quote found on a different page than the one cited keeps its yes, with the URL corrected
  to where the quote really is.
- Points config gained `answers` (`phone_only_booking: true_online_booking = no`), `conflicts`
  (the contradiction rule) and `labels` (breakdown text). An unknown signal is an error before
  any call.

### 6. Answering service split into AI vs human (same day)
- **What:** The first rubric disqualified any answering service. But a company paying people
  to answer its calls already spends money on call coverage, which makes it a replacement
  opportunity, not a bad fit.
- **Fix:**
  - `uses_answering_service` became two questions.
  - `uses_ai_receptionist` is a disqualifier.
  - `uses_human_answering_service` is a +15 timing signal. When it's unclear whether people
    or AI answer, the rubric says to answer the human one.
  - In the points table, the change is one line in `timing` and one in `disqualifiers`. No
    scoring code changed.
- **Also fixed:** Editing the rubric left the stored answers stale. They have no entries for
  the new questions, so a re-score would silently have treated both as `no_evidence`. Each
  classification now stores the sha256 of the rubric it was made with. A rubric change makes
  `sieve score` classify those companies again (shown in the dry run), and stale answers are
  never scored.

### 7. Classify input trimmed to ~8,000 characters of page text (2026-12-14)
- **What:** The first classify prompts sent up to 32,000 characters of page text, mostly
  navigation menus and boilerplate. That cost about $0.037 per company, so 150 companies
  would have gone over the $3 LLM cap.
- **Fix:**
  - Page text is capped at about 8,000 characters per company.
  - The sentences around each regex match (300 characters each side, cut at sentence ends)
    go in first. Then the start of each page fills what's left, hint pages before the
    homepage.
  - Excerpts are joined with `[...]`, and the model is told never to quote across one. The
    quote check still runs on the full page text.
  - Reviews, job posts, the summary and Maps hours are unchanged.
  - The LLM cap was raised to $6.00.
- **Measured on the 2 pilot companies, before and after:**

| | Input tokens | Output tokens | Cost |
|---|---|---|---|
| Independent HVAC contractor | 12,896 -> 9,504 | 742 -> 691 | $0.0332 -> $0.0259 |
| Plumbing/heating/AC company | 16,939 -> 11,220 | 765 -> 753 | $0.0415 -> $0.0300 |

- **Answers:**
  - Every answer asked both times was the same except one. One yes cited a different line of
    the same homepage.
  - The second company's `after_hours_gap` went from yes to no. The model's reason: a review
    shows an answering service takes after-hours calls, so calls are covered.
  - That review now lands under the new `uses_human_answering_service` (+15). The company
    scores 65 (okay) instead of being disqualified.
  - The flip comes from the rubric now asking about the answering service directly, not from
    lost evidence: the review is in both prompts.
  - No quotes were dropped.

### 8. The Claude cap now covers the whole campaign, and calls in flight are reserved
- **What:**
  - `max_llm_usd_per_run` was applied per command, so scrape, filter and score could each
    spend the full cap.
  - The budget check didn't count calls still running, so concurrent calls could pass the
    check together and overshoot.
  - The full run's upper bound (every classify call at its worst case) was far above the cap
    and would have been refused outright.
- **Fix:**
  - Each Claude stage gets the cap minus the Claude spend already logged in the campaign's
    database.
  - `Budget.check` reserves a call's worst case until `add` records its real cost.
  - A plan whose upper bound is over the cap warns and stops at the cap instead of refusing.
    Leftover companies are picked up by the next run.
  - Classify `max_tokens` went from 12,000 to 6,000. Pilot replies were about 750 tokens.
  - The first campaign's Claude cap is $5.50.

## 2026-12-14: first full run, stages 1-5

Ran source, scrape, filter and score on the full campaign: 12 towns, one search term and 6
Indeed searches. Every number below is from the run's own logs.

| Step | Companies |
|---|---|
| Raw places | 310 |
| After dedup | 304 (6 merged) |
| With a website | 190 |
| Scraped | 167 ok, 9 thin, 4 blocked, 10 failed (failed again on a retry) |
| Filter | 110 pass, 189 rejected, 5 retry (scrape failed); 292 decided by rules, 7 by Haiku |
| Scored | 110: 7 great, 71 okay, 25 bad, 7 disqualified |
| 65 or more | 30 (the target is 25) |

- **Spend:** Apify $3.5529 against an estimate of $5.76. Claude $2.9289, under the $5.50
  cap. Classify averaged $0.026 per company.
- **Quality checks:** 0 rows need review. 3 quotes dropped, out of 205 yes answers. 105
  companies have high confidence and 5 medium.
- **Disqualified (7):** 4 commercial only, 2 over 2,000 reviews, 2 franchise or chain. One
  company had two.

### 1. One dropped quote was our fault
- **What:** 4 quotes were dropped at first. Three were real misquotes: "We" for "I" in a
  review, "They do" for "I do", and one cut off with "...".
- The fourth was a false drop. Text extraction glued two words from separate tags, so the
  page reads "HoursMon to Fri". The model quoted "Hours Mon to Fri", which is what the page
  shows a visitor.
- **Fix:** If the plain match fails, the quote check compares again with every space removed.
  Every other character must still match in order. Re-scoring was free: dropped quotes went
  from 4 to 3, and that company went from 40 to 55.

### 2. Real quotes, doubtful answers: what the quote check can't catch
- The quote check proves a quote exists. It doesn't prove the answer follows from it. In the
  top 30:
  - **missed_call_reviews yes on a no-show:** a review about a technician not showing up on a
    weekend. The rubric says late technicians don't count.
  - **after_hours_gap yes on evidence of the opposite:** a homepage testimonial says the
    company answered on a Sunday and came within the hour.
- **Open:** Hand labels (`sieve eval`) will measure how often this happens. Possible fixes
  are tighter rubric wording or a second check on borderline answers.

### 3. A Google Maps listing linked to another company's website
- One top-30 company in Staten Island links to a website whose domain names a California
  town. Its site evidence may describe a different business.
- **Open:** Compare the phone number or address on the site with the Maps listing before
  scoring.

### 4. Hiring found almost nothing
- Indeed returned 33 job posts against 150 requested. One matched a company by exact
  normalized name, and that post is older than 60 days. No company earned hiring points.
- The 30 companies at 65 or more qualified on reviews, after-hours gaps and phone-only
  booking.
- **Open:** Fuzzy matching is ruled out by design. Better coverage would come from more job
  queries or matching on the company's domain where Indeed gives one.

## 2026-12-14: scoring fixes from the top 30, and a stopped re-score

Fixes from a hand review of the first top 30:
- **Rubric (private):**
  - `after_hours_gap` is yes only with evidence of limited coverage: listed hours ending
    before about 6pm, or no weekend hours, while selling emergency service; or a review saying
    the customer couldn't reach the company after hours. Advertising emergency service alone
    is not a gap.
  - "On call 24/7", "24/7 emergency response" and similar make `phone_answered_24_7` yes.
  - `missed_call_reviews` counts only unanswered or unreturned calls and messages. Technician
    no-shows, late arrivals and bad work don't count.
- **Website vs listing check (stage 4):**
  - A site that has neither the listing's phone nor its distinctive name words plus town, ZIP
    or state goes to Haiku. Haiku sees the start of the site text.
  - A clear mismatch is rejected as `website_mismatch`: "website doesn't match listing".
  - Of 3 sites sent to Haiku, 2 were rejected. One is a Texas business on a New York listing.
    The other is a site for another town and phone; that one is borderline.
  - A model decision is now reused only when the question is the same (new `question`
    column).
- **The suspected wrong website wasn't wrong:** the site I'd flagged in the first top 30 has
  a California town in its domain. But it gives the listing's phone and street address, so it
  matches. Its score fell anyway, because "Emergency HVAC" with no listed hours is no longer
  a gap.
- **Allowlist:** added "Mechanical contractor" and "Sheet metal contractor". 2 more
  companies pass the filter. Filter totals: 110 pass, 189 rejected, 5 retry.
- **Cap:** the Claude cap went to $10.00.
- **`sieve labels`:** writes 50 scored companies to `out/<campaign>/labels_blind.csv` with no
  score, band or answers. They're picked at evenly spaced score ranks and shuffled.

### The re-score stopped: the Anthropic account's own usage limit
- **What:** The rubric change made all 110 classifications stale. 39 were re-classified for
  $1.0326. Then every remaining call returned `400 You have reached your specified API usage
  limits`. That's a limit set on the Anthropic account, separate from sieve's cap. The failed
  calls cost nothing, and the 71 companies are still pending. Total Claude spend in this
  campaign is now $3.9638.
- **Handled as designed:**
  - Each failed call released its budget reservation and left no classification row, so the
    next `sieve score` picks up exactly those 71.
  - Stale answers are not scored in the meantime, so the scores table holds only the 39
    companies scored under the current rubric.
- **What the 39 show (rubric before and after):**
  - `after_hours_gap` went yes to no for 12 companies, and no or no_evidence to yes for 2.
  - `phone_answered_24_7` became yes for 14.
  - `missed_call_reviews` went yes to no for 1, the no-show review case.
  - 13 of these 39 were in the old top 30. 5 of those 13 are still at 65 or higher, and 1
    company that was below 65 now reaches it.
- **The contradiction rule fired 3 times.** Each site claims "24/7 emergency response" or
  "on call 24/7" and also lists hours ending at 4:30-5pm. The model answered yes to both
  questions despite the rubric's "listed hours outweigh" line. Code gave the gap 0 and set
  `needs_review`.
- The blind label sheet was drawn from the last complete scoring (110 companies under the
  previous rubric), minus the 2 companies now rejected as website mismatches. The sheet shows
  no scores, so the scores only spread the picks across the range.

## 2026-12-15: re-score finished, prompt caching, quote patterns

The Anthropic spend limit was raised, and `sieve score` classified the 71 pending companies.

### 1. Prompt caching on the classify call
- **What:** The system prompt (instructions plus the rubric, about 3,950 tokens) is the same
  for every company.
- **Fix:**
  - The prompt carries `cache_control`, and the first call runs alone to write the cache.
  - Cost now counts cache writes at 1.25x and reads at 0.1x the input price.
  - The budget's worst case prices every prompt token as a write.
- **Measured, same rubric:**

| | Companies | Uncached input / company | Cache read / company | Cost / company |
|---|---|---|---|---|
| No caching | 39 | 9,789 tokens | 0 | $0.0265 |
| With caching | 71 | 5,522 tokens | 3,952 tokens (one 4,009-token write) | $0.0189 |

  Cost per company fell 29%.

### 2. Quote patterns: the answer must rest on the right evidence
- **What:** After the re-score, two of the 16 companies at 65 or more had
  `after_hours_gap: yes` resting on an emergency-service line ("…emergency repairs…") with no
  listed hours. The model's reasons pointed to Google Maps hours, which are context and can't
  be quoted, or admitted the site doesn't clearly sell emergency service.
- **Fix:**
  - New `points.quote_patterns`: a page quote for `after_hours_gap` must show listed hours
    (a time, "9-5" or "closed") or calls going to a message ("leave a message",
    "voicemail").
  - Review quotes are exempt.
  - A miss becomes `no_evidence` and counts as a dropped quote.
- **One false drop on the first try:** a site's "If it's after hours or the weekend, please
  leave a message…" was dropped. That is real evidence of limited coverage, so the message
  phrases were added to the pattern.
- Plain "after hours" stays out of the pattern, because "emergency service after hours" is
  the advertising-only case.
- Re-scoring was free each time.

### 3. Result: 14 companies at 65 or more, down from 30
- **Bands:** 2 great, 59 okay, 41 bad, 8 disqualified. 3 need review and 3 quotes were
  dropped.
- **Scores:** 85 (2), 70 (5), 65 (7), 60 (4), 55 (1), 50 (42), 40 (39), 30 (2), 0 (8).
- **New disqualification:** one company now matches `uses_ai_receptionist`.
- **Of the first top 30, 13 are still at 65 or more.** All 17 that fell lost
  `after_hours_gap`:
  - 7 advertised emergency service without limited listed hours.
  - 7 have site text the model read as round-the-clock coverage ("on call 24/7", "24/7
    emergency response", hours to 10pm every day).
  - 2 hit the contradiction rule.
  - 1 failed the new quote pattern.
  - One of them also lost its missed-call answer, a no-show review.
- **Where the score now comes from:** 42 companies sit at exactly 50 (residential, 20-500
  reviews, rating 3.5+, no online booking) with no timing signal. Missed-call reviews (12
  companies) and the narrower after-hours gap (10) are what lift a company above 50. Hiring
  still contributes nothing.
- **Open (not decided):** the target of 25 at 65 or more isn't met. Possible levers are a
  lower threshold, more towns or search terms in sourcing, a working hiring signal, or a
  different points table. That's a decision for the campaign owner.

## 2026-12-15: threshold 60, settled contradictions, stages 6-8

Decisions applied:
- `score_threshold` is now 60 and `target_count` 20.
- **Settling the contradiction:** when the site lists early hours and its only 24/7 claim
  doesn't say calls are answered ("24/7 emergency response", "on call 24/7", "Open 24
  hours"), code settles it. `phone_answered_24_7` becomes no and the gap keeps its points.
  A row is flagged only when the quote says calls or phones are answered. All 3 flagged rows
  settled this way, and needs_review is now 0.
- **No double-counting, enforced in code:** one of the settled companies also has the
  answering-service signal, and its gap evidence is a review saying the answering service
  stopped taking calls at 4:30. New `points.exclusive` groups let only the first signal
  earned in a group score, here `[uses_human_answering_service, after_hours_gap]`. That
  company is 65, not 80.
- **Result:** 20 companies at 60 or more.

Stages built:
- **Stage 6 (`sieve cut`):** the `cut_list` table ranks every scored company and marks the
  kept ones. 20 kept.
- **Stage 7 (`sieve enrich`):**
  - Apollo people search (0 credits), then people match for one person per company.
  - Every response is cached by provider + endpoint + sha256 of the normalized inputs.
  - The credit cap is checked before each match. A 429 is retried once after `retry-after`.
  - `enrich_company` refuses any company not kept by stage 6, and two tests prove no request
    reaches Apollo in that case (hard rule 1).
  - The API facts were checked on docs.apollo.io: query-string parameters, and credits
    charged only when match returns data.
- **Stage 8 (`sieve export`):**
  - Haiku writes one first line from the strongest verified signal. Code checks the length,
    hype words, and no 4-word run copied from a review quote.
  - A rejected line is retried once with the line and the problem shown.
  - Writes `leads.csv` and `report.md` to `out/` (gitignored).

### 1. First lines kept landing at 21 words
- **What:** 3 of 20 lines failed twice at 21 words. The model stayed close to the 20-word
  example line.
- **Fix:** The prompt asks for at most 18 words while code still enforces 20. The retry shows
  the rejected line. All 20 lines now pass.
- **Observation:** 12 of the 20 lines are near-identical variations of the review example
  ("Noticed a few reviews mention calls going unreturned…"). They follow the tone rule but
  read like a template.

## 2026-12-15: varied first lines, Apollo run, final funnel

### 1. Review-based first lines read like one template
- **What:** 12 of the 20 lines came from the missed-call reviews signal, and all 12 were close
  copies of the example sentence in the prompt.
- **Fix:**
  - Each review-based line now gets its own structure from a list of 12, handed out in turn.
  - The model must use one company detail (town, a service, years in business) and return it
    in a `detail` field.
  - Code checks that the detail appears in the company's town or stage 3 summary, and that its
    words appear in the line.
  - No two of these lines may open with the same three words. They get two retries instead of
    one.
  - `sieve export --rewrite missed_call_reviews` cleared and rewrote just those 12.
- **Result:** all 12 passed, at $0.0023. By what the lines mention:
  - a town in 9;
  - a service in 2 (PTAC service, HVAC installations);
  - years in business in 1 ("nearly 28 years").
- 3 of the 12 still open with "Saw".

### 2. Apollo run (measured)
- **Plan:** 20 searches at 0 credits, up to 20 matches, cap 60. Dry run shown first.
- **Spent:** 9 credits. Matches that returned a person were charged 1 credit each, whether or
  not the email was available.
- **Hit rate across the 20 kept companies:**

| Result | Companies |
|---|---|
| Verified email | 6 |
| Person found, email "unavailable" | 3 |
| No matching person in Apollo | 11 |

- **What it shows:** the search found nobody with an owner, president, founder, CEO, GM or
  operations manager title at 11 of the 20 domains. Small HVAC shops are thin in Apollo.
  Apollo has no record at all, under those titles, for over half of them.
- **Enrichments avoided:** 90 scored companies and 284 sourced companies were never sent to
  Apollo.

### 3. Final funnel and cost
- 310 sourced → 304 after dedup → 190 with a website → 176 read → 110 passed the filter → 110
  scored → 20 at 60+ → 20 kept → 9 contacts → 6 verified emails.
- Cost: Apify $3.5529 + Claude $5.3101 = $8.8630, plus 9 Apollo credits.
  - $0.443 per kept company.
  - $1.477 per verified email.
- The report now shows cost per verified email next to cost per kept company.

## 2026-12-15: contact fallbacks, phones, first-line openings, two cost lines

### 1. Website fallback (free)
- **What:** for the 14 kept companies without a verified email, regex over the pages stage 3
  already read: public emails, and owner or founder names next to a title. Each match keeps
  its quote and URL and is checked with the same code as classify quotes.
- **Result:** 5 public emails: 1 with a first name, 2 role addresses (info@, appoint@), 2
  business-named Gmail addresses. No owner names.
- **What broke:**
  - A company history page named its founder from 1909. A name in the same sentence as a
    year before 1980 is now skipped.
  - The first version checked 200 characters around the name. That also skipped a real owner
    in the sentence next to an old year (seen in a test), so the check is now sentence-scoped.
  - Then a bank's president, mentioned on the same page ("bank president <name>"), came
    through. When the title comes first, the word before it must be "our", "the", "meet"
    or similar, or punctuation.
  - Text extraction glued a label to an address ("Emailname@gmail.com"). When one match ends
    with another, the shorter is kept.

### 2. Apollo open search (domain only)
- 11 domains searched at 0 credits. Apollo had nobody at all at 10 of them.
- One domain returned 12 people (technicians, CSR, sales, accounting, office manager). Only
  the office manager fit `fallback_titles`. The match cost 1 credit and returned the email as
  "unavailable".
- **Takeaway:** for small HVAC shops, the misses are missing records, not a title filter that
  was too narrow.

### 3. Phones and contact source in leads.csv
- Every row has the Google Maps phone in E.164, plus `contact_source` (apollo, website, or
  Apollo name + website email) and the website quote and URL when used.
- Final split of the 20: 6 verified email, 5 website email (not verified), 9 phone only.

### 4. First lines: at most 3 start with the same word
- 11 of 20 started with "Saw". `export` now rewrites the lines past a cap of 3 per first word,
  keeping the top-ranked ones, with openings handed out in turn.
- **What broke:** the two answering-service lines (their evidence is a review) went through
  the missed-call structures and lost their point. One said customers call "around the clock",
  which no evidence says. Fix:
  - The missed-call structures and the company-detail rule now apply only to unanswered-call
    signals.
  - The answering-service hint says not to claim when or how often customers call.
- **Result:** first words are Saw 3, Who 2, Your 2, Some 2, everything else once. Rewrites
  cost $0.0019.

### 5. Two cost lines
- **Cost of this build:** $8.8655 + 10 Apollo credits. That is all logged spend, debugging
  re-runs included.
- **Estimated cost to repeat this run:** $6.0530 + 10 credits. For each logged item, only the
  spend from the last run that logged it counts.
  - It's on the high side: 39 of the final classify calls ran before prompt caching
    ($0.0265 vs $0.0189), and 2 companies classified once were later rejected by the domain
    check.

## 2026-12-16: sieve eval, first label check, empty-scrape fix

### 1. `sieve eval`
- New command. It matches hand labels to companies by website domain (else exact normalized
  name), counts disqualified as bad, and prints the confusion matrix, how many of each label
  the cut kept, and every miss with its breakdown, labeled-bad-but-kept first.
- Each run goes in `eval_runs` with the sha of the labels file and of the points table. A
  second `--holdout` run on the same labels file is refused.

### 2. First result on the 50 labels (tuning set)
- **0 of 13 "bad" companies kept.** 4 of them scored 50, inside the okay band but under the
  60 cut.
- **58% exact-label match (29 of 50).** Tuning set, and the labels are not blind, so this
  number is optimistic. It is not the number to quote; the holdout is.
- 14 of the 21 misses come from where the band lines sit, not from ranking: nearly every
  company earns the full 40 fit points, so scores bunch at 40, 50 and 65. 11 labeled okay
  scored exactly 40 (okay starts at 45); 3 labeled great were kept at 65 (great starts at 75).
- The rubric, points and band lines were **not** changed after the labels came in.

### 3. What broke: refused summaries reached classify
- For sites whose read returned no text (or a sign-in page, or another business), the stage 3
  summarizer replied "I can't write a summary because the website text is empty..." and that
  reply was stored as the summary. Classify then got it as context. 10 stored summaries were
  refusals; 3 of those companies had passed the filter and been classified with it.
- **Fix:**
  - No summary call when a site has no page text.
  - A reply matching the refusal pattern is not stored.
  - Both are marked in `scrapes.summary_skipped` and never reach classify.
  - Scoring sets `needs_review` with reason `empty_scrape`; the report and `sieve score`
    count them.
  - `sieve score` clears stored refusals and deletes only those companies' classifications,
    so only they are classified again.
- **Result:** 3 companies re-classified for $0.0480. No score changed; all 3 are now
  `needs_review: empty_scrape`. Cost of this build is now $8.9135 + 10 Apollo credits;
  estimated cost to repeat, $6.0476 + 10 credits.

### 4. v2
- **Lead-gen / not-a-real-shop check.** The 4 companies labeled bad that scored 50 have only
  fit points and no online booking. Nothing in the rubric asks whether the site is a lead-gen
  page rather than a real shop, or whether HVAC is the main business.

## 2026-12-16: next_action column, Google Sheet claim removed

- **Docs said more than the code did.** README, CLAUDE.md and how-it-works.md described an
  optional Google Sheet export. Nothing reads `output.google_sheet` and there is no gspread
  code. The docs now say "planned, not built", and the config field has a comment saying so.
- **`next_action` in leads.csv**, computed in code from the contact outcome, no model:
  verified email -> `email`, website email -> `email (verify first)`, phone only -> `call`,
  not kept -> `skip`. leads.csv holds kept companies only, so `skip` never appears in it.
- **Re-run export** (0 model calls, $0): 6 email, 5 email (verify first), 9 call.

## 2026-12-16: landing page (site/), deployed to Vercel

- **What:** `site/` is a landing page built on the ChatDeck template by ShadcnDeck (Next.js,
  shadcn/ui, MIT). The design, components, animations and dark mode are the template's; only
  the content changed. The Team section is removed. Live at https://sieve-dun.vercel.app.
- **Content:** hero, "Built with" as plain text (no logos), a video placeholder for a Loom
  embed, 6 features, "What sieve found", "What a run costs" from `docs/results.md` (the repeat
  cost labeled as an estimate), "How to use it" with the real CLI commands and an excerpt of the
  example campaign and rubric, a 5-question FAQ, and a footer crediting the template.
- **What broke:**
  - The template has no LICENSE file; its README says MIT. `site/LICENSE` reproduces the MIT
    text with that note and the credit.
  - Headless Chrome screenshots caught the scroll animations half-run, and the page's
    `min-h-screen` pushed the footer out of a tall window. Screenshots now come from a script
    that scrolls the page at a normal viewport, then takes a full-page shot.
  - Long commands overflowed their boxes on a 390px screen; code blocks now wrap.
- **Privacy:** the evidence section first used word-for-word review quotes. A quote copied
  exactly can be searched back to the shop, so review evidence is now a short paraphrase
  labeled "(paraphrased from a Google review)". Website quotes (office hours) stay word for
  word. Checks before deploy: the privacy grep on `site/`, every company name and domain in the
  campaign database, and every 6-word run of all 2,697 stored reviews; none appear on the site.
