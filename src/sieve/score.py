"""Stage 5c-d, score, band and confidence, all in code.

In: checked answers (stage 5b) and data facts (review count, rating, state, job posts with
dates). Out: score, a readable breakdown, band, confidence and a needs-review flag.

Each signal in the points table is one of:
- a data signal: review_count_A_B, review_count_over_N, rating_X_Y_plus (3_5 means 3.5),
  hiring_phone_staff (a matched job post dated within HIRING_DAYS), outside_area (state not in
  allowed_states), supply_or_school (name matches an excluded pattern);
- a rubric question, earned on a checked "yes";
- a signal listed in `points.answers`, earned on the answer given there.
Fit points plus timing points (timing capped); any disqualifier sets the score to 0.
A conflict (two answers that can't both be yes) zeroes one signal and flags the row for review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sieve.config import Campaign
from sieve.filter import state_code
from sieve.scrape import word_pattern
from sieve.verify import Checked

HIRING_DAYS = 60             # only job posts dated within this many days count (CLAUDE.md, 5c)

_REVIEWS_RANGE = re.compile(r"review_count_(\d+)_(\d+)$")
_REVIEWS_OVER = re.compile(r"review_count_over_(\d+)$")
_RATING = re.compile(r"rating_(\d+)_(\d+)_plus$")
DATA_SIGNALS = ("hiring_phone_staff", "outside_area", "supply_or_school")


@dataclass
class Job:
    title: str
    posted_at: str | None    # ISO date from Indeed's postingDateParsed
    url: str | None = None


@dataclass
class Facts:
    name: str
    review_count: int | None
    rating: float | None
    state: str | None
    jobs: list[Job] = field(default_factory=list)


@dataclass
class Result:
    score: int
    fit: int
    timing: int
    band: str
    breakdown: str
    disqualifiers: list[str]
    needs_review: bool
    review_reasons: list[str]
    signals: list[str]               # every signal that earned points


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.replace(tzinfo=None)


def recent_jobs(jobs: list[Job], today: datetime) -> list[Job]:
    """Jobs dated within HIRING_DAYS of today. A job with no date doesn't count."""
    cutoff = today - timedelta(days=HIRING_DAYS)
    return [j for j in jobs if (d := parse_date(j.posted_at)) and cutoff <= d <= today + timedelta(days=1)]


def check_signals(campaign: Campaign, questions: list[str]) -> None:
    """Every signal in the points table must be something code knows how to compute."""
    pts = campaign.points
    names = [k for k in pts.fit] + [k for k in pts.timing if k != "cap"] + pts.disqualifiers
    for name in names:
        if (name in DATA_SIGNALS or name in questions or name in pts.answers
                or _REVIEWS_RANGE.match(name) or _REVIEWS_OVER.match(name) or _RATING.match(name)):
            continue
        raise ValueError(f"points: {name!r} is not a data signal, a rubric question, or in points.answers")
    for name, rule in pts.answers.items():
        q = rule.split("=")[0].strip()
        if q not in questions:
            raise ValueError(f"points.answers: {name!r} refers to {q!r}, which isn't a rubric question")
    for c in pts.conflicts:
        for q in [*c.if_yes, c.zero]:
            if q not in questions and q not in names:
                raise ValueError(f"points.conflicts: {q!r} isn't a rubric question or a signal")


def _data_signal(name: str, facts: Facts, campaign: Campaign, today: datetime) -> str | None:
    """The breakdown label if the data signal holds, else None."""
    reviews = facts.review_count or 0
    if m := _REVIEWS_RANGE.match(name):
        return f"{reviews} reviews" if int(m[1]) <= reviews <= int(m[2]) else None
    if m := _REVIEWS_OVER.match(name):
        return f"{reviews} reviews (over {m[1]})" if reviews > int(m[1]) else None
    if m := _RATING.match(name):
        floor = float(f"{m[1]}.{m[2]}")
        return f"rating {facts.rating:g}" if facts.rating is not None and facts.rating >= floor else None
    if name == "hiring_phone_staff":
        recent = recent_jobs(facts.jobs, today)
        return f"hiring {recent[0].title}" if recent else None
    if name == "outside_area":
        code = state_code(facts.state)
        allowed = {s.upper() for s in campaign.filter.allowed_states}
        return f"outside area ({code})" if code and code not in allowed else None
    if name == "supply_or_school":
        hit = next((p for p in campaign.filter.exclude_name_patterns if word_pattern(p).search(facts.name)), None)
        return f"name contains '{hit}'" if hit else None
    return None


def settle_conflicts(campaign: Campaign, checked: list[Checked]) -> list[Checked]:
    """Settle conflicts that have a `settle` rule: when every `if_yes` answer is yes and the
    `settle` question's quote doesn't match `review_if_quote_matches`, that answer becomes
    "no" (with a note in its reason). Conflicts left standing are flagged by `score`."""
    by_q = {c.question: c for c in checked}
    for conflict in campaign.points.conflicts:
        if not conflict.settle or not all(by_q.get(q) and by_q[q].answer == "yes" for q in conflict.if_yes):
            continue
        target = by_q[conflict.settle]
        pattern = conflict.review_if_quote_matches
        if pattern and target.quote and re.search(pattern, target.quote, re.IGNORECASE):
            continue
        target.answer = "no"
        target.reason = (f"{target.reason or ''} [settled by code: {conflict.reason}; the quote doesn't say "
                         "calls are answered, so the listed hours win]").strip()
    return checked


def score(campaign: Campaign, facts: Facts, checked: list[Checked], today: datetime) -> Result:
    pts = campaign.points
    answers = {c.question: c.answer for c in checked}
    labels = pts.labels

    def earned(name: str) -> str | None:
        if name in pts.answers:
            q, want = (p.strip() for p in pts.answers[name].split("="))
            return labels.get(name, name.replace("_", " ")) if answers.get(q) == want else None
        if name in answers:
            return labels.get(name, name.replace("_", " ")) if answers[name] == "yes" else None
        return _data_signal(name, facts, campaign, today)

    # Conflicts: both yes -> the `zero` signal earns nothing and the row needs review.
    zeroed: set[str] = set()
    review_reasons: list[str] = []
    for c in pts.conflicts:
        if all(answers.get(q) == "yes" for q in c.if_yes):
            zeroed.add(c.zero)
            review_reasons.append(c.reason)

    dqs = [(name, label) for name in pts.disqualifiers if (label := earned(name))]
    if dqs:
        breakdown = " | ".join(f"{label} -> 0" for _, label in dqs) + " = 0"
        return Result(0, 0, 0, "disqualified", breakdown, [n for n, _ in dqs], bool(review_reasons),
                      review_reasons, [n for n, _ in dqs])

    parts: list[str] = []
    signals: list[str] = []
    fit = 0
    for name, points in pts.fit.items():
        if label := earned(name):
            fit += points
            parts.append(f"{label} +{points}")
            signals.append(name)
    labels_earned = {name: earned(name) for name in pts.timing if name != "cap"}
    shadowed: dict[str, str] = {}             # signal -> the signal in its exclusive group that counts
    for group in pts.exclusive:
        first = next((g for g in group if labels_earned.get(g)), None)
        shadowed.update({g: first for g in group if first and g != first and labels_earned.get(g)})
    timing_raw = 0
    for name, points in pts.timing.items():
        if name == "cap":
            continue
        label = labels_earned[name]
        if not label:
            continue
        if name in zeroed:
            parts.append(f"{label} +0 (needs review)")
            continue
        if name in shadowed:
            parts.append(f"{label} +0 (counted once, with {labels.get(shadowed[name], shadowed[name])})")
            continue
        timing_raw += points
        parts.append(f"{label} +{points}")
        signals.append(name)
    timing = min(timing_raw, pts.timing_cap)
    if timing < timing_raw:
        parts.append(f"timing capped at {pts.timing_cap} (-{timing_raw - timing})")
    total = fit + timing
    breakdown = (" | ".join(parts) or "no signals") + f" = {total}"
    return Result(total, fit, timing, band(total, campaign), breakdown, [], bool(review_reasons),
                  review_reasons, signals)


def band(total: int, campaign: Campaign) -> str:
    if total >= campaign.bands.great:
        return "great"
    return "okay" if total >= campaign.bands.okay else "bad"


def confidence(scrape_status: str | None, pages: int, review_texts: int, checked: list[Checked]) -> tuple[str, str]:
    """(high | medium | low, detail), from evidence completeness only.

    Three parts, each 0 to 1, averaged: the website (2+ pages read = 1, one page or a thin site
    = 0.5, nothing = 0), review texts (5+ = 1, 1-4 = 0.5, none = 0), and the share of rubric
    questions answered yes or no after the quote check. 0.75+ is high, 0.5+ medium.
    """
    site = 1.0 if scrape_status == "ok" and pages >= 2 else 0.5 if scrape_status in ("ok", "thin") else 0.0
    reviews = 1.0 if review_texts >= 5 else 0.5 if review_texts else 0.0
    answered = sum(c.answer in ("yes", "no") for c in checked)
    share = answered / len(checked) if checked else 0.0
    value = (site + reviews + share) / 3
    level = "high" if value >= 0.75 else "medium" if value >= 0.5 else "low"
    detail = (f"{pages} page{'s' if pages != 1 else ''}, {review_texts} review text"
              f"{'s' if review_texts != 1 else ''}, {answered}/{len(checked)} questions answered")
    return level, detail
