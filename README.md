<div align="center">

<h1>sieve</h1>

<h3>Score every company against your ICP before you pay to enrich it.</h3>

<p><b>Live site: <a href="https://sieve-dun.vercel.app">sieve-dun.vercel.app</a></b></p>

<p>sieve pulls every company in your target area, reads their websites and reviews, and scores
each one from facts it can quote.<br>Only the companies that qualify get enriched, so you pay for
contacts you will actually email.</p>

<!-- DEMO GIF: replace with docs/assets/demo.gif once a pilot run is recorded -->
<p><i>Demo GIF coming soon.</i></p>

<p><sub>✓ Free and open source &nbsp;&nbsp; ✓ One YAML file per campaign &nbsp;&nbsp; ✓ Every claim cited &nbsp;&nbsp; ✓ Measured on real companies</sub></p>

</div>

---

> **Status:** stages 1-8 and `sieve eval` built and run once on the first campaign. The
> frozen holdout is next; see [docs/build-log.md](docs/build-log.md). Every number below is
> measured; TBD means not measured yet.

## Results

| What | Result | Notes |
|---|---|---|
| Accuracy on a frozen holdout | **TBD** | Tuning set so far: 58% exact-label match on 50, 0 of 13 "bad" kept (labels not blind) |
| Companies sourced → qualified | 310 → 20 | First campaign: HVAC owners in NJ and NYC |
| Contacts for the 20 kept | 6 verified, 5 website, 9 phone only | Website emails are public addresses on their own site; every row has the Maps phone |
| Enrichments avoided | 90 scored, 284 sourced | Companies sieve never sent to Apollo |
| Quotes dropped by the check | 3 of 209 | "Yes" answers whose quote wasn't in the evidence or wasn't the evidence asked for |
| Cost per qualified company | $0.446 | Claude + Apify, plus 10 Apollo credits in all |
| Total cost of the first run | $8.91 + 10 Apollo credits | Claude $5.36 (including one full re-classification), Apify $3.55 |
| Estimated cost to repeat it | $6.05 + 10 Apollo credits | Last run per item only, no debugging re-runs |

**How to read these.** TBD. This section will say how many companies were labeled, who labeled
them, which numbers are optimistic (tuned on the same companies) and which to quote (the
holdout).

**A trade-off I chose.** TBD, after the first real run.

## Why qualify first

The usual order is: build a list, enrich everyone, then sort out who fits. Enrichment is the
expensive step, and most of the list was never going to fit. sieve reverses the order. It reads
free and cheap evidence first (maps listings, reviews, websites, job posts), scores every
company, cuts the list, and only then pays for contacts at the companies that made the cut.

## What it does

1. **Sources broadly.** Every company in the area from Google Maps, with ratings and recent
   reviews, plus open job posts that signal timing. Nothing is filtered at the source.
2. **Dedups by exact domain and phone.** No fuzzy guessing.
3. **Reads each website.** Up to 4 pages, a short factual summary, and regex matches (24/7,
   emergency, booking) kept as evidence for step 5, never as answers.
4. **Filters cheaply.** Free rules first, a cheap model only for what the rules can't decide.
   Disqualified companies keep their reason.
5. **Classifies and scores.** Claude answers fixed yes/no questions with quotes. Code checks
   the quotes and computes the score.
6. **Cuts** to the top N above your threshold.
7. **Enriches only the cut.** One decision-maker and a verified email per company, cached, with
   a credit cap.
8. **Writes the output.** A first line per company, a CSV your sequencer can import, and a
   report with the funnel and the costs. (A Google Sheet export is planned, not built.)

## Every signal is checked in code

Claude never gets to assert something without proof. For every "yes" it must return a short
quote copied from the company's own pages or reviews, plus the URL. Code then searches that
company's evidence for the quote. If it isn't there, the answer becomes "no evidence", earns no
points, and is counted in the report as a dropped quote.

## Scores you can read

The score comes from a points table in the campaign YAML, not from a model. Every row carries its
breakdown:

```
residential +20 | 140 reviews +10 | rating 4.6 +10 | hiring dispatcher +30 | missed-call review +20 = 90
```

Fit is capped at 40 and timing at 60. Any disqualifier (franchise, an AI receptionist already in
place, commercial only, outside the area) sets the score to 0. To change how companies rank, edit
the numbers. The prompts don't change.

## How it compares

| | **sieve** | Enrich everything | Manual research | AI scoring only |
|---|:---:|:---:|:---:|:---:|
| Qualify before paying | ✅ | ❌ | ✅ | ⚠️ usually after enrichment |
| Evidence on every row | ✅ quote + URL, checked | ❌ | ⚠️ if you write it down | ❌ model's word |
| Explainable score | ✅ point breakdown | ❌ | ⚠️ in your head | ⚠️ a rationale, not a formula |
| Measured accuracy | ✅ frozen holdout | ❌ | ❌ | Rarely |
| Scales past 500 rows | ✅ | ✅ | ❌ | ✅ |
| Contacts at the end | ✅ only for the cut | ✅ for everyone | ✅ slowly | Varies |
| New campaign in minutes | ✅ one YAML + one rubric | ⚠️ new table | ❌ | ⚠️ new prompt |

## Architecture

```mermaid
flowchart LR
  BRIEF["Campaign YAML + rubric"] --> SRC["1. Source<br/>Apify Maps + Indeed"]
  SRC --> DEDUP["2. Dedup<br/>exact domain / phone"]
  DEDUP --> SCRAPE["3. Scrape + summarize<br/>httpx, regex, Haiku"]
  SCRAPE --> FILTER["4. Cheap filter<br/>rules, then Haiku"]
  FILTER --> CLS["5. Classify<br/>Sonnet, quotes"]
  CLS --> CHECK["Quote check<br/>code"]
  CHECK --> SCORE["Score + band<br/>code, points table"]
  SCORE --> CUT["6. Cut<br/>top N over threshold"]
  CUT --> ENRICH["7. Enrich<br/>Apollo, cached, capped"]
  ENRICH --> OUT["8. First lines, CSV,<br/>report.md"]
  DB[("DuckDB<br/>one file per campaign")] -.- SRC & SCRAPE & SCORE & ENRICH
```

## Stack

| Part | Built with |
|---|---|
| Pipeline | Python 3.11+, uv, Typer, httpx (async), DuckDB |
| Parsing | selectolax (HTML to text), regex |
| Models | Claude Haiku 5.5 (summary, filter, first lines), Claude Sonnet 5.5 (classification, structured outputs). Scores are plain code, no model. |
| Sources | Apify Google Maps scraper, Apify Indeed scraper, or your own CSV |
| Enrichment | Apollo people search (free) and people match (1 credit per email) |
| Config | YAML validated by pydantic, rubric in markdown |
| Review | Google Sheets: planned, not built |
| Tests | pytest on saved fixtures |

## Run it locally

```bash
uv sync
cp .env.example .env              # ANTHROPIC_API_KEY, APIFY_TOKEN, APOLLO_API_KEY
uv run pytest
uv run sieve source --campaign example --pilot --dry-run   # lists every paid call and its cost
uv run sieve source --campaign example --pilot             # 1 town, 1 search, ~10 places; asks first
uv run sieve scrape --campaign example --pilot             # read each website, write summaries
uv run sieve filter --campaign example --pilot --show      # free rules, then a cheap model
uv run sieve score --campaign example --pilot --show       # classify, check quotes, score in code
```

Keys only ever come from `.env`.

## Make it your own

1. Copy `campaigns/example.yaml` and `campaigns/example.rubric.md` to `campaigns/<name>.*`.
   Your campaign files are gitignored.
2. Set your area, search terms, job titles that signal timing, and spend caps.
3. Write your yes/no questions in the rubric, with what counts and what doesn't.
4. Set the points table and the threshold.
5. Run `--pilot` first, check the breakdowns, then run the full campaign.

## How it's measured

- **Hand labels first.** 50 companies (10 clear yes, 10 clear no, 30 unsure) labeled great,
  okay or bad from the rubric alone, before looking at any scores.
- **Tuning changes the points table only,** never the labels.
- **A frozen holdout.** New companies, run once with the points table frozen. That is the
  number to quote.
- Method, confusion matrix and every miss by cause: [docs/results.md](docs/results.md).

## Known gaps

- `sieve eval` compares hand labels to bands. The holdout run is still to come.
- No check yet for lead-gen sites posing as local shops, or for businesses where HVAC is a
  side line (v2).
- Phone-only companies (no website) are dropped because we can't scrape or enrich them.
- Websites that block non-browser clients, or that render their text with JavaScript, give
  thin evidence and low confidence. sieve doesn't run a browser.
- sieve respects robots.txt, so a site that disallows crawling is never read.

## Self-serve vs done-with-you

<table>
  <tr>
    <td valign="top" width="50%">
      <h3>Self-serve</h3>
      <b>Free</b>, MIT licensed, runs on your machine with your own keys.
      <ul>
        <li>One YAML file and one rubric per campaign</li>
        <li>Spend caps, a dry run and a cheap pilot mode</li>
        <li>Cited, scored, sequencer-ready CSV</li>
        <li>An eval script to measure your own rubric</li>
      </ul>
    </td>
    <td valign="top" width="50%">
      <h3>Done-with-you</h3>
      <b>Let's talk.</b> I set it up with you and prove it on your market.
      <ul>
        <li>Your ICP written as a rubric and a points table</li>
        <li>A pilot run, reviewed together</li>
        <li>Hand labels and a holdout accuracy report on your data</li>
        <li>The first list, ready for your sequencer</li>
      </ul>
    </td>
  </tr>
</table>

## FAQ

<details>
<summary><b>Does Claude decide who qualifies?</b></summary>

No. Claude answers fixed yes/no questions and has to quote its evidence. Code checks the quotes
and adds up the points from your YAML.
</details>

<details>
<summary><b>What does a run cost?</b></summary>

TBD until measured. Each paid API has a cap in the campaign file, and `--dry-run` prints every
planned paid call with its estimated cost before anything runs.
</details>

<details>
<summary><b>Will re-running pay twice?</b></summary>

No. Every stage resumes from the campaign's DuckDB file, and every enrichment response is
cached by provider, endpoint and a hash of the normalized inputs.
</details>

<details>
<summary><b>Can I skip Apify?</b></summary>

Yes. `sieve source --campaign <name> --from-csv companies.csv` loads your own list.
</details>

---

<div align="center">

<sub>Built by <b>Akshay Iyer</b> · <a href="LICENSE">MIT License</a><br>
Ideas from <a href="https://github.com/eliasstravik/rowbound">Rowbound</a> and
<a href="https://github.com/eliasstravik/stockpile">Stockpile</a> by Elias Stråvik, and
<a href="https://github.com/jross21/lead-triage">LeadFit</a> by Julian Ross.</sub>

</div>
