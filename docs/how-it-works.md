# How sieve works

sieve scores every company against your ICP before it pays to enrich anything, then outputs a
cited list a sequencer can import. The order is the point: qualify first, enrich last.

**The core rule: Claude gathers facts, code does the math.** Plain data gives exact facts
(review count, rating, job posts, regex matches on the website). Claude only reads messy text
and answers fixed yes/no questions, each backed by a word-for-word quote and its URL. Code checks
every quote, then computes the score from a points table in the campaign YAML.

## The stages

| # | Stage | Paid? | What happens |
|---|---|---|---|
| 0 | Brief | no | `campaigns/<name>.yaml` (ICP, area, target count, threshold, points table, disqualifiers, models, spend caps) and `campaigns/<name>.rubric.md` (each yes/no question defined precisely). |
| 1 | Source broad | Apify | Every company in the target area from the Google Maps actor (name, website, phone, address, category, rating, review count, latest reviews). Open job posts from the Indeed actor, matched to companies by exact normalized name only. Nothing is filtered here. `--from-csv` is the manual fallback. |
| 2 | Dedup | no | Domains normalized (no `www`, directory and social links dropped) and US phones reduced to 10 digits. Rows sharing a domain or phone merge. Exact matches only. |
| 3 | Scrape + summarize | Claude (cheap) | Homepage plus up to 3 same-site pages. Regex facts with no model: 24/7 line, emergency service, answering-service vendor, franchise name, online booking. A cheap model writes a short factual summary from the scraped text only. |
| 4 | Cheap filter | Claude (cheap) | Free rules first (no website, too few reviews, excluded names, answering vendor, franchise, outside the area). A cheap model decides only what the rules can't. Disqualified is a real outcome with a reason, not a leftover bucket. |
| 5 | Classify + score | Claude (strong) | The model answers the rubric questions with quotes. Code checks the quotes, computes the score, band and confidence. |
| 6 | Cut | no | Keep the top `target_count` at or above `score_threshold`. |
| 7 | Enrich | Apollo | Only now. Find the owner or GM at each kept domain and a verified email. Cached, capped, and logged with enrichments avoided. |
| 8 | Personalize + output | Claude (cheap) | One first line per company from its strongest verified signal. Sequencer CSV, optional Google Sheet, and `report.md`. |

## The quote check

For every question the model answers `yes`, `no` or `no_evidence`. Every `yes` must include a
short quote copied from the evidence and the URL it came from. Code then searches that
company's own scraped pages and review texts for the quote (after normalizing whitespace,
quotes and case). If the quote isn't there, the answer becomes `no_evidence` and the dropped
quote is counted, per company and per run. A signal that can't be found in the evidence earns
no points.

## The points table

From the first campaign (HVAC owners, AI receptionist offer):

| Group | Signal | Points | Source |
|---|---|---|---|
| Fit (max 40) | Serves homeowners | +20 | rubric question |
| | 20 to 500 reviews (proxy for ~5 to 50 employees) | +10 | data |
| | Rating 3.5 or higher | +10 | data |
| Timing (capped at 60) | Hiring phone staff (dispatcher, CSR, receptionist) | +30 | job posts dated in the last 60 days |
| | A review mentions missed calls or no callback | +20 | rubric question |
| | Sells emergency service with no 24/7 line | +15 | regex |
| | Booking is by phone only | +10 | rubric question |
| Disqualifiers (score = 0) | Answering service, franchise or chain, supply or school, outside the area, commercial only, more than 2,000 reviews | | rubric, regex, data |

Every row stores its breakdown, for example:

```
residential +20 | 140 reviews +10 | rating 4.6 +10 | hiring dispatcher +30 | missed-call review +20 = 90
```

Bands come from score thresholds in the YAML (great, okay, bad). Confidence comes from evidence
completeness: pages read, review texts available and how many questions had evidence. It is
computed in code too.

## Spend

Every paid API has a cap in the campaign YAML (Claude dollars, Apify dollars, Apollo credits).
`--dry-run` lists every planned paid call with its estimated cost before anything runs.
`--pilot` runs every stage on one town, one search term and about 10 places, under a $0.60 cap,
so a change can be tested end to end before a full run.
