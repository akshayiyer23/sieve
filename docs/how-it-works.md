# How sieve works

sieve scores every company against your ICP before it pays to enrich anything, then outputs a
cited list a sequencer can import. The order is the point: qualify first, enrich last.

**The core rule: Claude gathers facts, code does the math.** Plain data gives exact facts
(review count, rating, job posts). Claude only reads messy text
and answers fixed yes/no questions, each backed by a word-for-word quote and its URL. Code checks
every quote, then computes the score from a points table in the campaign YAML.

## The stages

| # | Stage | Paid? | What happens |
|---|---|---|---|
| 0 | Brief | no | `campaigns/<name>.yaml` (ICP, area, target count, threshold, points table, disqualifiers, models, spend caps) and `campaigns/<name>.rubric.md` (each yes/no question defined precisely). |
| 1 | Source broad | Apify | Every company in the target area from the Google Maps actor (name, website, phone, address, category, rating, review count, latest reviews). Open job posts from the Indeed actor, matched to companies by exact normalized name only. Nothing is filtered here. `--from-csv` is the manual fallback. |
| 2 | Dedup | no | Domains normalized (no `www`, directory and social links dropped) and US phones reduced to 10 digits. Rows sharing a domain or phone merge. Exact matches only. |
| 3 | Scrape + summarize | Claude (cheap) | Homepage plus up to 3 same-site pages, respecting robots.txt. Regex matches with no model (24/7, emergency service, answering-service vendor, franchise name, online booking), each stored with its text and URL as evidence for stage 5. A cheap model writes a short factual summary from the scraped text only. |
| 4 | Cheap filter | Claude (cheap) | Free rules on data fields first: no website, too few reviews, Google Maps category, excluded names, a franchise brand in the business name, outside the area. A site that couldn't be read is `retry`, not rejected. A website that doesn't match its Google Maps listing (no shared phone, or no shared name and town) goes to the model, and a clear mismatch is rejected: "website doesn't match listing". A cheap model decides only what the rules can't (no category, a plumber whose site but not name mentions heating, unknown state), from the stage 3 summary. Every decision is stored with its stage (rules or model) and reason. Rejected is a real outcome, not a leftover bucket. |
| 5 | Classify + score | Claude (strong) | The model answers the rubric questions with quotes, using the regex matches as pointers. Code checks the quotes, computes the score, band and confidence. |
| 6 | Cut | no | Keep the top `target_count` at or above `score_threshold`. |
| 7 | Enrich | Apollo | Only now. Find the owner or GM at each kept domain and a verified email. Cached, capped, and logged with enrichments avoided. |
| 8 | Personalize + output | Claude (cheap) | One first line per company from its strongest verified signal. Sequencer CSV and `report.md` (Google Sheet export planned, not built). |

## The quote check

For every question the model answers `yes`, `no` or `no_evidence`. Every `yes` must include a
short quote copied from the evidence and the URL it came from. Code then searches that
company's own scraped pages and review texts for the quote (after normalizing whitespace,
quotes and case). If the quote isn't there, the answer becomes `no_evidence` and the dropped
quote is counted, per company and per run. A signal that can't be found in the evidence earns
no points.

## Regex matches are evidence, not answers

Stage 3's regex matches are cheap and free, but they can't read context. In the pilot, one
company listed office hours of 8:00am to 4:30pm on weekdays next to "24/7 Emergency Service
Available". A regex for "24/7" would say the phone is answered around the clock; the page says
the opposite. Other matches were a callback form next to "schedule an appointment", and a duct
cleaner calling itself "your local service experts".

So every regex match is stored with its text and URL and passed to the stage 5 model as a
pointer. The model answers the rubric question (with a quote that code checks), and only the
answer earns points. Stage 4 rules use data fields only, such as the business name and the
Google Maps category, never site text.

## The points table

From the first campaign (HVAC owners, AI receptionist offer):

| Group | Signal | Points | Source |
|---|---|---|---|
| Fit (max 40) | Serves homeowners | +20 | rubric question |
| | 20 to 500 reviews (proxy for ~5 to 50 employees) | +10 | data |
| | Rating 3.5 or higher | +10 | data |
| Timing (capped at 60) | Hiring phone staff (dispatcher, CSR, receptionist) | +30 | job posts dated in the last 60 days |
| | A review mentions missed calls or no callback | +20 | rubric question |
| | After-hours gap: sells emergency service while listed hours end before ~6pm or skip weekends, or a review says they couldn't be reached after hours. Advertising emergency service alone doesn't count | +15 | rubric question (`after_hours_gap`) |
| | Pays for a human answering service: already pays for call coverage, a replacement opportunity | +15 | rubric question (`uses_human_answering_service`) |
| | No true online booking: customers can't pick a time slot themselves | +10 | rubric question (`true_online_booking` is `no`) |
| Disqualifiers (score = 0) | AI receptionist already in place, franchise or chain, supply or school, outside the area, commercial only, more than 2,000 reviews | | rubric, data |

An answering service where it's unclear whether people or AI answer counts as a human
answering service: a timing signal, not a disqualifier.

The rubric also asks `phone_answered_24_7` (reachable around the clock: "on call 24/7", "24/7
emergency response"; listed office hours that end early outweigh a general 24/7 line). It earns no points itself; it's recorded with the office hours for
the reviewer and the first line. If the model answers `yes` to both `phone_answered_24_7` and
`after_hours_gap`, the answers contradict each other: code gives 0 for `after_hours_gap` and
flags the row `needs_review`. The report counts those rows.

Every row stores its breakdown, for example:

```
residential +20 | 140 reviews +10 | rating 4.6 +10 | hiring dispatcher +30 | missed-call review +20 = 90
```

Bands come from score thresholds in the YAML (great, okay, bad). Any disqualifier gives the
band `disqualified`, a first-class outcome rather than a low score. Confidence comes from
evidence completeness, computed in code: the average of three parts, each 0 to 1. They are the
website (2+ pages read = 1, one page or a thin site = 0.5), review texts (5+ = 1, 1 to 4 = 0.5),
and the share of questions answered yes or no after the quote check. 0.75 or more is high,
0.5 or more medium, otherwise low.

The quote check is also why a review can outweigh a website. In the pilot, one company's site
advertised 24-hour emergency service and listed weekday office hours, which looks like an
after-hours gap. But a customer review said an answering service took their call and the
owner called back soon after. The model quoted that review and code found it in the review
text. The first rubric treated any answering service as a disqualifier, which dropped the
company. It now asks two questions instead: an AI receptionist disqualifies (the company
already has what the offer sells), while a human answering service earns timing points (it
already pays for call coverage, so the offer would be a replacement).

## Spend

Every paid API has a cap in the campaign YAML (Claude dollars, Apify dollars, Apollo credits).
`--dry-run` lists every planned paid call with its estimated cost before anything runs.
`--pilot` runs every stage on one town, one search term and about 10 places, under a $0.60 cap,
so a change can be tested end to end before a full run.
