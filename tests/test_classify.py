"""Stage 5: the quote check, every points rule, the 60-day hiring rule, the contradiction rule,
confidence, and the classify step's cap and re-runs. Fake companies only; no network."""

import asyncio
import json
from datetime import datetime

import pytest

from sieve import db
from sieve.classify import (
    CLASSIFY_PREAMBLE,
    answer_schema,
    classify_pending,
    classify_prompt,
    load_evidence,
    pending_classifications,
    rubric_questions,
    score_all,
    select_excerpts,
)
from sieve.config import Conflict, load_campaign
from sieve.llm import Budget, Completion
from sieve.score import Facts, Job, check_signals, confidence, recent_jobs, score, settle_conflicts
from sieve.verify import Checked, Source, check_all, check_answer, normalize

TODAY = datetime(2026, 12, 14)
QUESTIONS = ["residential_hvac", "missed_call_reviews", "phone_answered_24_7", "after_hours_gap",
             "true_online_booking", "uses_ai_receptionist", "uses_human_answering_service", "franchise_or_chain",
             "commercial_only"]
HOME = "https://example-comfort.example/"
CONTACT = "https://example-comfort.example/contact"
MAPS = "https://www.google.com/maps/place/?q=place_id:FAKE1"
SOURCES = [
    Source.of(HOME, "page", "We keep your home comfortable all year.\nHours 8:00am-4:30pm Weekdays   "
                            "24/7 Emergency Service Available"),
    Source.of(CONTACT, "page", "Call us at 555-010-0001. We’ll call you back to schedule."),
    Source.of(MAPS, "review", "Left two voicemails and never got a call back."),
    Source.of(HOME, "embed", "https://book.servicetitan.com/fake-widget"),
]


def hvac_campaign():
    """The example campaign with the HVAC points table shape and fake rubric questions."""
    c = load_campaign("example")
    rubric = "# Fake rubric\n\n## Questions\n\n" + "".join(f"### {q}\nDefinition.\n\n" for q in QUESTIONS) + \
        "## Answer rules\n\n1. Quote word for word.\n"
    points = c.points.model_copy(update={
        "fit": {"residential_hvac": 20, "review_count_20_500": 10, "rating_3_5_plus": 10},
        "timing": {"cap": 60, "hiring_phone_staff": 30, "missed_call_reviews": 20, "after_hours_gap": 15,
                   "uses_human_answering_service": 15, "phone_only_booking": 10},
        "disqualifiers": ["uses_ai_receptionist", "franchise_or_chain", "supply_or_school", "outside_area",
                          "commercial_only", "review_count_over_2000"],
        "answers": {"phone_only_booking": "true_online_booking = no"},
        "conflicts": [Conflict(if_yes=["phone_answered_24_7", "after_hours_gap"], zero="after_hours_gap",
                               reason="contradiction: 24/7 answered vs after-hours gap")],
        "labels": {"residential_hvac": "residential", "missed_call_reviews": "missed-call review",
                   "after_hours_gap": "after-hours gap", "phone_only_booking": "no online booking",
                   "franchise_or_chain": "franchise or chain", "uses_ai_receptionist": "AI receptionist",
                   "uses_human_answering_service": "pays for an answering service"},
    })
    filt = c.filter.model_copy(update={"allowed_states": ["NJ", "NY"],
                                       "exclude_name_patterns": ["supply", "school", "duct"]})
    c = c.model_copy(update={"points": points, "filter": filt})
    c.rubric_text = rubric
    return c


def yes(quote, url=HOME):
    return {"answer": "yes", "quote": quote, "url": url, "reason": None}


# --- 5b: the quote check ----------------------------------------------------------------------

def test_exact_quote_is_kept():
    c = check_answer("residential_hvac", yes("We keep your home comfortable all year."), SOURCES)
    assert (c.answer, c.url, c.dropped) == ("yes", HOME, None)


def test_whitespace_and_case_are_normalized():
    c = check_answer("after_hours_gap", yes("hours 8:00AM-4:30pm weekdays 24/7 emergency"), SOURCES)
    assert c.answer == "yes"


def test_curly_and_straight_quotes_match_both_ways():
    straight = check_answer("true_online_booking", yes("We'll call you back to schedule.", CONTACT), SOURCES)
    assert straight.answer == "yes"
    curly_src = [Source.of(HOME, "page", "Don't wait - we're here.")]
    assert check_answer("x", yes("Don’t wait - we’re here."), curly_src).answer == "yes"


def test_quote_wrapped_in_quote_marks_still_matches():
    assert check_answer("x", yes('"Left two voicemails"', MAPS), SOURCES).answer == "yes"


def test_words_glued_by_text_extraction_still_match():
    glued = [Source.of(HOME, "page", "Astoria, NY 11105 HoursMon to Fri: 7AM to 7PM Emergency: 24/7 Service Area")]
    assert check_answer("x", yes("Hours Mon to Fri: 7AM to 7PM Emergency: 24/7"), glued).answer == "yes"
    assert check_answer("x", yes("Hours Mon to Sat: 7AM to 7PM"), glued).answer == "no_evidence"


HOURS = (r"\d{1,2}(:\d{2})?\s*(am|pm|a\.m\.|p\.m\.)|\b\d{1,2}\s*[-–—]\s*\d{1,2}\b|\bclosed\b"
         r"|leave a message|voicemail|answering machine")


@pytest.mark.parametrize("quote,kind,kept", [
    ("Hours Monday - Friday 8:30am - 4:45pm Emergency Services Available", "page", True),
    ("Mon–Fri 9–5 · Sun 9–3 · Text anytime", "page", True),
    ("Saturday - Sunday: Closed for the weekend", "page", True),
    ("If it's after hours or the weekend, please leave a message and a technician will call", "page", True),
    ("Emergency service available after hours", "page", False),     # an offer, not a gap
    ("emergency repairs, or a complete system installation, we're here to serve you", "page", False),
    ("Nobody picked up when I called at night", "review", True),     # reviews are exempt
])
def test_quote_patterns_require_the_right_evidence(quote, kind, kept):
    src = [Source.of(MAPS if kind == "review" else HOME, kind, quote)]
    c = check_answer("after_hours_gap", yes(quote, src[0].url), src, HOURS)
    assert (c.answer == "yes") is kept
    if not kept:
        assert c.dropped == "quote isn't the evidence this question needs (points.quote_patterns)"


def test_made_up_quote_is_dropped_to_no_evidence():
    c = check_answer("phone_answered_24_7", yes("Our phones are answered by a live person 24/7."), SOURCES)
    assert (c.answer, c.model_answer) == ("no_evidence", "yes")
    assert c.dropped == "quote not found in this company's pages or reviews"


def test_paraphrase_and_spliced_quotes_are_dropped():
    assert check_answer("x", yes("Left voicemails and never got a callback"), SOURCES).answer == "no_evidence"
    assert check_answer("x", yes("comfortable all year ... Emergency Service"), SOURCES).answer == "no_evidence"


def test_yes_without_quote_or_too_short_is_dropped():
    assert check_answer("x", {"answer": "yes", "quote": None, "url": None}, SOURCES).dropped == "no quote given"
    assert check_answer("x", yes("home"), SOURCES).dropped == "quote too short to check"


def test_wrong_url_is_corrected_to_where_the_quote_is():
    c = check_answer("missed_call_reviews", yes("never got a call back", HOME), SOURCES)
    assert (c.answer, c.url) == ("yes", MAPS)


def test_embed_url_is_quotable():
    c = check_answer("true_online_booking", yes("https://book.servicetitan.com/fake-widget"), SOURCES)
    assert c.answer == "yes"


def test_no_and_no_evidence_pass_through_and_missing_questions_are_no_evidence():
    checked = check_all({"residential_hvac": {"answer": "no", "quote": "ignored", "url": None}},
                        ["residential_hvac", "commercial_only"], SOURCES)
    assert [(c.answer, c.quote) for c in checked] == [("no", None), ("no_evidence", None)]


def test_normalize():
    assert normalize("  A “B”\n\tC  ") == 'a "b" c'


# --- 5c: points ---------------------------------------------------------------------------------

def checked(**answers):
    return [Checked(q, answers.get(q, "no"), None, None, None, answers.get(q, "no")) for q in QUESTIONS]


def facts(reviews=176, rating=4.6, state="New Jersey", jobs=(), name="Example Comfort Heating"):
    return Facts(name, reviews, rating, state, list(jobs))


def test_breakdown_reads_like_the_spec():
    r = score(hvac_campaign(), facts(), checked(residential_hvac="yes", after_hours_gap="yes",
                                                true_online_booking="yes"), TODAY)
    assert r.breakdown == "residential +20 | 176 reviews +10 | rating 4.6 +10 | after-hours gap +15 = 55"
    assert (r.score, r.fit, r.timing, r.band) == (55, 40, 15, "okay")


@pytest.mark.parametrize("reviews,earns", [(19, False), (20, True), (500, True), (501, False), (None, False)])
def test_review_count_range(reviews, earns):
    r = score(hvac_campaign(), facts(reviews=reviews), checked(true_online_booking="yes"), TODAY)
    assert ("review_count_20_500" in r.signals) is earns


@pytest.mark.parametrize("rating,earns", [(3.4, False), (3.5, True), (5.0, True), (None, False)])
def test_rating_floor(rating, earns):
    r = score(hvac_campaign(), facts(rating=rating), checked(true_online_booking="yes"), TODAY)
    assert ("rating_3_5_plus" in r.signals) is earns


def test_rubric_signal_needs_a_checked_yes():
    camp = hvac_campaign()
    for answer in ("no", "no_evidence"):
        r = score(camp, facts(), checked(residential_hvac=answer, true_online_booking="yes"), TODAY)
        assert "residential_hvac" not in r.signals


def test_phone_only_booking_needs_true_online_booking_no():
    camp = hvac_campaign()
    assert "phone_only_booking" in score(camp, facts(), checked(true_online_booking="no"), TODAY).signals
    for answer in ("yes", "no_evidence"):
        r = score(camp, facts(), checked(true_online_booking=answer), TODAY)
        assert "phone_only_booking" not in r.signals


def test_timing_is_capped():
    jobs = [Job("HVAC Dispatcher", "2026-12-01T10:00:00.000Z")]
    r = score(hvac_campaign(), facts(jobs=jobs),
              checked(residential_hvac="yes", missed_call_reviews="yes", after_hours_gap="yes"), TODAY)
    # 30 + 20 + 15 + 10 = 75 timing, capped at 60
    assert (r.timing, r.score) == (60, 100)
    assert "timing capped at 60 (-15)" in r.breakdown and r.band == "great"


@pytest.mark.parametrize("answer_dq", ["uses_ai_receptionist", "franchise_or_chain", "commercial_only"])
def test_rubric_disqualifier_zeroes_the_score(answer_dq):
    r = score(hvac_campaign(), facts(), checked(residential_hvac="yes", **{answer_dq: "yes"}), TODAY)
    assert (r.score, r.band, r.disqualifiers) == (0, "disqualified", [answer_dq])
    assert r.breakdown.endswith("-> 0 = 0")


def test_data_disqualifiers():
    camp = hvac_campaign()
    assert score(camp, facts(state="Pennsylvania"), checked(), TODAY).disqualifiers == ["outside_area"]
    assert score(camp, facts(reviews=2400), checked(), TODAY).disqualifiers == ["review_count_over_2000"]
    assert score(camp, facts(name="Mock HVAC Supply"), checked(), TODAY).disqualifiers == ["supply_or_school"]
    assert score(camp, facts(state=None), checked(), TODAY).disqualifiers == []   # unknown is not outside


def test_human_answering_service_is_a_timing_signal_not_a_disqualifier():
    r = score(hvac_campaign(), facts(), checked(residential_hvac="yes", uses_human_answering_service="yes",
                                                true_online_booking="yes"), TODAY)
    assert r.disqualifiers == [] and r.band == "okay"
    assert r.breakdown == ("residential +20 | 176 reviews +10 | rating 4.6 +10 | "
                           "pays for an answering service +15 = 55")


def test_answering_service_and_gap_are_counted_once():
    camp = hvac_campaign()
    camp.points.exclusive = [["uses_human_answering_service", "after_hours_gap"]]
    r = score(camp, facts(), checked(residential_hvac="yes", uses_human_answering_service="yes",
                                     after_hours_gap="yes", true_online_booking="yes"), TODAY)
    assert r.timing == 15 and "after_hours_gap" not in r.signals
    assert "after-hours gap +0 (counted once, with pays for an answering service)" in r.breakdown
    alone = score(camp, facts(), checked(after_hours_gap="yes", true_online_booking="yes"), TODAY)
    assert "after_hours_gap" in alone.signals


def test_ai_receptionist_disqualifies_even_with_a_human_service():
    r = score(hvac_campaign(), facts(), checked(uses_ai_receptionist="yes", uses_human_answering_service="yes"),
              TODAY)
    assert (r.score, r.band, r.disqualifiers) == (0, "disqualified", ["uses_ai_receptionist"])


def test_every_disqualifier_is_listed():
    r = score(hvac_campaign(), facts(state="Pennsylvania"), checked(franchise_or_chain="yes"), TODAY)
    assert r.disqualifiers == ["franchise_or_chain", "outside_area"]
    assert r.breakdown == "franchise or chain -> 0 | outside area (PA) -> 0 = 0"


# --- the 60-day hiring rule ----------------------------------------------------------------------

@pytest.mark.parametrize("posted,counts", [
    ("2026-12-11T20:03:09.627Z", True),     # 3 days
    ("2026-10-15T00:00:00.000Z", True),     # exactly 60 days
    ("2026-10-14T23:59:00.000Z", False),    # just over 60 days
    ("2026-02-28T04:45:14.886Z", False),    # the pilot's 9-month-old "live" post
    (None, False),
    ("not a date", False),
])
def test_hiring_counts_only_within_60_days(posted, counts):
    jobs = [Job("HVAC Dispatcher", posted)]
    assert bool(recent_jobs(jobs, TODAY)) is counts
    r = score(hvac_campaign(), facts(jobs=jobs), checked(true_online_booking="yes"), TODAY)
    assert ("hiring_phone_staff" in r.signals) is counts
    if counts:
        assert "hiring HVAC Dispatcher +30" in r.breakdown


# --- the contradiction rule ---------------------------------------------------------------------

def test_contradiction_zeroes_after_hours_gap_and_needs_review():
    r = score(hvac_campaign(), facts(), checked(residential_hvac="yes", phone_answered_24_7="yes",
                                                after_hours_gap="yes", true_online_booking="yes"), TODAY)
    assert "after_hours_gap" not in r.signals and r.timing == 0
    assert "after-hours gap +0 (needs review)" in r.breakdown
    assert r.needs_review and r.review_reasons == ["contradiction: 24/7 answered vs after-hours gap"]


SETTLING = Conflict(if_yes=["phone_answered_24_7", "after_hours_gap"], zero="after_hours_gap",
                    reason="contradiction: 24/7 answered vs after-hours gap", settle="phone_answered_24_7",
                    review_if_quote_matches=r"\banswer|\bpick(s|ed)?\s+up\b|live (person|operator|agent|voice)"
                                            r"|dispatcher|receptionist|\bphones?\b")


def contradiction(phone_quote):
    camp = hvac_campaign()
    camp.points.conflicts = [SETTLING]
    ch = checked(residential_hvac="yes", phone_answered_24_7="yes", after_hours_gap="yes", true_online_booking="yes")
    next(c for c in ch if c.question == "phone_answered_24_7").quote = phone_quote
    ch = settle_conflicts(camp, ch)
    return score(camp, facts(), ch, TODAY), {c.question: c for c in ch}


@pytest.mark.parametrize("quote", ["4 Sons Mechanical Inc. provides 24/7 emergency response.",
                                   "We are on call 24/7 to serve our customers in their time of need.",
                                   "Open 24 hours, 7 days a week."])
def test_early_hours_win_over_a_general_24_7_line(quote):
    r, by_q = contradiction(quote)
    assert "after_hours_gap" in r.signals and not r.needs_review
    assert by_q["phone_answered_24_7"].answer == "no" and "settled by code" in by_q["phone_answered_24_7"].reason


@pytest.mark.parametrize("quote", ["Our phones are answered 24/7 by a live person.",
                                   "A dispatcher is available around the clock."])
def test_explicit_24_7_answering_still_needs_review(quote):
    r, by_q = contradiction(quote)
    assert "after_hours_gap" not in r.signals and r.needs_review
    assert by_q["phone_answered_24_7"].answer == "yes"


def test_no_contradiction_when_only_one_is_yes():
    r = score(hvac_campaign(), facts(), checked(after_hours_gap="yes"), TODAY)
    assert "after_hours_gap" in r.signals and not r.needs_review


# --- 5d: band, confidence, config checks --------------------------------------------------------

def test_bands_follow_thresholds():
    camp = hvac_campaign()   # great 75, okay 45 in the example campaign
    assert [score(camp, facts(reviews=1, rating=1.0), checked(**a), TODAY).band for a in (
        {"residential_hvac": "yes", "true_online_booking": "yes"},                       # 20
        {"residential_hvac": "yes", "missed_call_reviews": "yes", "true_online_booking": "yes",
         "after_hours_gap": "yes"},                                                       # 55
    )] == ["bad", "okay"]


def test_confidence_from_evidence_completeness():
    all_answered = checked()
    assert confidence("ok", 4, 10, all_answered)[0] == "high"
    half = [Checked(q, "no_evidence" if i % 2 else "no", None, None, None, "no") for i, q in enumerate(QUESTIONS)]
    level, detail = confidence("thin", 1, 2, half)
    assert level == "medium" and detail == "1 page, 2 review texts, 5/9 questions answered"
    assert confidence("failed", 0, 0, half)[0] == "low"


def test_unknown_signal_is_an_error():
    camp = hvac_campaign()
    camp.points.fit["mystery_signal"] = 5
    with pytest.raises(ValueError, match="mystery_signal"):
        check_signals(camp, QUESTIONS)


def test_example_campaign_signals_all_resolve():
    c = load_campaign("example")
    check_signals(c, rubric_questions(c.rubric_text))


def test_rubric_questions_in_order():
    assert rubric_questions(hvac_campaign().rubric_text) == QUESTIONS
    with pytest.raises(ValueError):
        rubric_questions("# no questions here")


# --- 5a: classify, the cap, re-runs -------------------------------------------------------------

class FakeClassifier:
    def __init__(self, answers: dict, fail: bool = False):
        self.answers, self.fail = answers, fail
        self.prompts: list[str] = []
        self.schema = answer_schema(QUESTIONS)

    async def __call__(self, system: str, prompt: str) -> Completion:
        assert system.startswith(CLASSIFY_PREAMBLE) and "## Questions" in system
        self.prompts.append(prompt)
        parsed = None if self.fail else self.schema.model_validate(
            {"answers": {q: self.answers.get(q, {"answer": "no", "quote": None, "url": None, "reason": None})
                         for q in QUESTIONS}, "summary": "Fictional HVAC company."})
        return Completion(None, "claude-sonnet-5-5", 12000, 800, "end_turn", parsed)


@pytest.fixture
def con(tmp_path):
    connection = db.connect(tmp_path / "score.duckdb")
    connection.execute(
        "INSERT INTO places_raw (place_id, source, search_key, name, raw) VALUES ('FAKE1', 'google_maps', 'k', "
        "'Example Comfort Heating', ?)", [json.dumps({"url": MAPS, "openingHours": [{"day": "Monday", "hours": "8 AM to 4:30 PM"}]})])
    connection.execute("INSERT INTO reviews VALUES ('FAKE1', 0, 'Left two voicemails and never got a call back.', 2, '2026-11-01')")
    connection.execute("INSERT INTO jobs (job_key, search_key, title, url, posted_at) VALUES "
                       "('j1', 'k', 'HVAC Dispatcher', 'https://jobs.example/1', '2026-12-01T00:00:00.000Z')")
    for cid, name in (("example-comfort.example", "Example Comfort Heating"), ("sample-air.example", "Sample Air")):
        connection.execute(
            "INSERT INTO companies (company_id, name, domain, category, rating, review_count, state, place_ids, "
            "hiring_urls) VALUES (?, ?, ?, 'HVAC contractor', 4.6, 140, 'New Jersey', ?, ?)",
            [cid, name, cid, ["FAKE1"] if cid.startswith("example") else [],
             ["https://jobs.example/1"] if cid.startswith("example") else []])
        connection.execute("INSERT INTO scrapes (company_id, website, status, pages, chars, scraped_at, summary) "
                           "VALUES (?, ?, 'ok', 2, 100, ?, 'Fictional summary.')", [cid, f"https://{cid}/", db.now()])
        connection.execute("INSERT INTO filter_decisions (company_id, decision, stage, reason, run_id, decided_at) "
                           "VALUES (?, 'pass', 'rules', 'passed every rule', 'r', ?)", [cid, db.now()])
    connection.execute("INSERT INTO pages (company_id, url, kind, status, text, fetched_at) VALUES "
                       "('example-comfort.example', ?, 'home', 200, ?, ?), ('example-comfort.example', ?, 'contact', 200, ?, ?)",
                       [HOME, "We keep your home comfortable all year. Hours 8:00am-4:30pm Weekdays 24/7 Emergency Service Available",
                        db.now(), CONTACT, "Call us. We’ll call you back to schedule.", db.now()])
    connection.execute("INSERT INTO facts VALUES ('example-comfort.example', 'has_24_7', NULL, "
                       "'Weekdays 24/7 Emergency Service Available', ?, 'text')", [HOME])
    yield connection
    connection.close()


def classify(con, judge, cap=1.0):
    camp = hvac_campaign()
    run_id = db.start_run(con, "score", "example", True, 0.0)
    budget = Budget(cap)
    done, errors = asyncio.run(classify_pending(con, run_id, pending_classifications(con, camp.rubric_text),
                                                camp, judge, budget))
    return done, errors, budget


def test_prompt_has_every_kind_of_evidence(con):
    prompt = classify_prompt(load_evidence(con, "example-comfort.example"))
    assert f'<page url="{HOME}">' in prompt and f'<review url="{MAPS}" stars="2.0" date="2026-11-01">' in prompt
    assert 'Regex matches (pointers to where to look, NOT answers' in prompt
    assert '"HVAC Dispatcher" posted 2026-12-01' in prompt
    assert "Monday: 8 AM to 4:30 PM" in prompt and "Fictional summary." in prompt


def test_classify_store_check_and_score_end_to_end(con):
    fake = FakeClassifier({
        "residential_hvac": yes("We keep your home comfortable all year."),
        "missed_call_reviews": yes("Left two voicemails and never got a call back.", MAPS),
        "after_hours_gap": yes("24/7 Emergency Service Available"),
        "phone_answered_24_7": yes("A live person answers every call, day or night."),   # made up
        "true_online_booking": {"answer": "no", "quote": None, "url": None, "reason": "callback form"},
    })
    done, errors, budget = classify(con, fake)
    assert (done, errors) == (2, [])
    per_call = (12000 * 2.00 + 800 * 10.00) / 1_000_000
    assert budget.spent_usd == pytest.approx(2 * per_call)
    logged = con.execute("SELECT count(*), sum(usd) FROM spend WHERE item LIKE 'classify|%'").fetchone()
    assert logged[0] == 2 and logged[1] == pytest.approx(2 * per_call)

    counts = score_all(con, hvac_campaign(), TODAY)
    row = con.execute("SELECT score, band, score_breakdown, dropped_quotes, needs_review, answers "
                      "FROM scores WHERE company_id = 'example-comfort.example'").fetchone()
    # The made-up 24/7 quote is dropped, so there's no contradiction and the gap keeps its points.
    assert row[3] == 1 and row[4] is False
    assert row[2] == ("residential +20 | 140 reviews +10 | rating 4.6 +10 | hiring HVAC Dispatcher +30 | "
                      "missed-call review +20 | after-hours gap +15 | no online booking +10 | "
                      "timing capped at 60 (-15) = 100")
    answers = {a["question"]: a for a in json.loads(row[5])}
    assert answers["phone_answered_24_7"]["answer"] == "no_evidence"
    assert answers["phone_answered_24_7"]["model_answer"] == "yes"
    # Sample Air has no pages or reviews, so every quote is dropped.
    assert counts["dropped_quotes"] == 1 + 4 and counts["scored"] == 2
    # ...and is flagged for review: it was scored on Maps data alone.
    assert counts["empty_scrape"] == 1
    assert con.execute("SELECT needs_review, review_reason FROM scores WHERE company_id = 'sample-air.example'"
                       ).fetchone() == (True, "empty_scrape")


def test_rerun_never_reclassifies(con):
    classify(con, FakeClassifier({}))
    again = FakeClassifier({})
    done, _, budget = classify(con, again)
    assert (done, again.prompts, budget.spent_usd) == (0, [], 0)


def test_classify_stops_before_the_cap(con):
    fake = FakeClassifier({})
    done, errors, budget = classify(con, fake, cap=0.05)
    assert done == 0 and fake.prompts == [] and any("cap" in e for e in errors)


def test_invalid_reply_is_logged_and_retried(con):
    done, errors, budget = classify(con, FakeClassifier({}, fail=True))
    assert done == 0 and len(errors) == 2 and budget.spent_usd > 0
    assert con.execute("SELECT count(*) FROM spend WHERE item LIKE 'classify|%'").fetchone()[0] == 2
    assert len(pending_classifications(con, hvac_campaign().rubric_text)) == 2


def test_rubric_change_reclassifies_and_stale_answers_are_never_scored(con):
    classify(con, FakeClassifier({}))
    assert score_all(con, hvac_campaign(), TODAY)["scored"] == 2
    changed = hvac_campaign()
    changed.rubric_text += "\n6. A new answer rule.\n"
    assert len(pending_classifications(con, changed.rubric_text)) == 2
    assert score_all(con, changed, TODAY)["scored"] == 0          # stale rows aren't scored
    run_id = db.start_run(con, "score", "example", True, 0.0)
    fake = FakeClassifier({})
    done, _ = asyncio.run(classify_pending(con, run_id, pending_classifications(con, changed.rubric_text),
                                           changed, fake, Budget(1.0)))
    assert done == 2 and len(fake.prompts) == 2
    assert con.execute("SELECT count(*) FROM classifications").fetchone()[0] == 2   # replaced, not added
    assert score_all(con, changed, TODAY)["scored"] == 2


# --- the classify input trim -------------------------------------------------------------------

def _filler(n_sentences: int, word: str) -> str:
    return " ".join(f"This is {word} sentence number {i} about nothing in particular." for i in range(n_sentences))


def test_excerpts_keep_match_sentences_and_respect_the_budget():
    home_text = _filler(200, "home") + " Hours 8:00am-4:30pm Weekdays. 24/7 Emergency Service Available. " + \
        _filler(200, "later")
    about_text = "About us. " + _filler(100, "about")
    pages = [(HOME, home_text, "home"), ("https://example-comfort.example/about", about_text, "about")]
    facts = [("has_24_7", None, "24/7 Emergency Service Available", HOME, "text")]
    out = select_excerpts(pages, facts, ["services", "about", "contact"], budget=2_000)
    total = sum(len(e) for _, es in out for e in es)
    assert 1_500 <= total <= 2_000
    assert [u for u, _ in out] == ["https://example-comfort.example/about", HOME]   # hint page first
    home = dict(out)[HOME]
    assert any("Hours 8:00am-4:30pm Weekdays. 24/7 Emergency Service Available." in e for e in home)
    assert all(e in home_text for e in home)                     # excerpts are verbatim
    assert dict(out)["https://example-comfort.example/about"][0].startswith("About us.")


def test_short_pages_are_sent_whole():
    pages = [(HOME, "We keep your home comfortable all year.", "home")]
    assert select_excerpts(pages, [], [], budget=8_000) == [(HOME, ["We keep your home comfortable all year."])]


def test_prompt_marks_gaps(con):
    prompt = classify_prompt(load_evidence(con, "example-comfort.example"), ["contact"])
    assert "[...] marks a gap: never quote across it." in prompt
    assert prompt.index(f'<page url="{CONTACT}">') < prompt.index(f'<page url="{HOME}">')


# --- the blind label sheet ----------------------------------------------------------------------

def test_blind_sample_hides_scores_and_spans_the_range(tmp_path):
    from sieve.evaluate import BLIND_COLUMNS, blind_sample, write_blind

    con = db.connect(tmp_path / "blind.duckdb")
    for i in range(100):
        cid = f"co{i:03d}.example"
        con.execute("INSERT INTO companies (company_id, name, domain, rating, review_count, place_ids) "
                    "VALUES (?, ?, ?, 4.5, ?, [])", [cid, f"Fake Company {i:03d}", cid, i])
        con.execute("INSERT INTO scores (company_id, answers, dropped_quotes, score, fit, timing, band, "
                    "score_breakdown, confidence, needs_review, scored_at) VALUES (?, '[]', 0, ?, 0, 0, 'okay', "
                    "'secret breakdown', 'high', false, ?)", [cid, i, db.now()])
    rows = blind_sample(con, 50)
    assert len(rows) == 50 and list(rows[0]) == BLIND_COLUMNS
    assert all(r["label"] == "" for r in rows)
    picked = sorted(int(r["name"][-3:]) for r in rows)
    assert picked[0] <= 2 and picked[-1] >= 97                 # lowest and highest scorers both in
    assert [int(r["name"][-3:]) for r in rows] != sorted(picked, reverse=True)   # not in score order
    assert blind_sample(con, 50) == rows                        # same sheet every time
    out = tmp_path / "labels_blind.csv"
    write_blind(rows, out)
    text = out.read_text()
    assert text.splitlines()[0] == ",".join(BLIND_COLUMNS)
    assert "secret breakdown" not in text and "okay" not in text and "score" not in text.lower()



def test_eval_compares_labels_to_bands(tmp_path):
    from sieve import evaluate

    con = db.connect(tmp_path / "eval.duckdb")
    for cid, name, band, pts, kept in [("a.example", "Fake A", "okay", 65, True),
                                         ("b.example", "Fake B", "disqualified", 0, False),
                                         ("c.example", "Fake C", "okay", 50, False)]:
        con.execute("INSERT INTO companies (company_id, name, name_norm, domain, place_ids) VALUES (?, ?, ?, ?, [])",
                    [cid, name, name.lower(), cid])
        con.execute("INSERT INTO scores (company_id, answers, dropped_quotes, score, fit, timing, band, "
                    "score_breakdown, confidence, needs_review, scored_at) VALUES (?, '[]', 0, ?, 0, 0, ?, "
                    "'x', 'high', false, ?)", [cid, pts, band, db.now()])
        con.execute("INSERT INTO cut_list VALUES (?, 1, ?, ?, 'r', ?)", [cid, pts, kept, db.now()])
    path = tmp_path / "labels.csv"
    path.write_text("\ufeffname,website,label\nFake A,https://www.a.example/,Great\n"
                    "Fake B,https://b.example/,bad\nFake C,,bad\nFake D,https://d.example/,okay\nFake E,,\n",
                    encoding="utf-8")
    labeled = evaluate.read_labels(path)
    assert len(labeled) == 4                                     # blank label skipped, BOM and case handled
    rows, missing = evaluate.compare(con, labeled)
    assert [lb["name"] for lb in missing] == ["Fake D"]
    by = {r.name: r for r in rows}
    assert by["Fake B"].predicted == "bad"                       # disqualified counts as bad
    assert by["Fake C"].band == "okay"                           # matched by name when there's no website
    assert evaluate.accuracy(rows) == pytest.approx(1 / 3)
    m = evaluate.confusion(rows)
    assert m["great"]["okay"] == 1 and m["bad"]["bad"] == 1 and m["bad"]["okay"] == 1
    sha = evaluate.file_sha(path)
    evaluate.record_run(con, sha, "p", True, 3, 0.33)
    with pytest.raises(ValueError, match="holdout runs once"):
        evaluate.record_run(con, sha, "p", True, 3, 0.33)
    evaluate.record_run(con, sha, "p", False, 3, 0.33)           # tuning runs are unlimited
    path.write_text("name,website,label\nFake A,a.example,maybe\n")
    with pytest.raises(ValueError, match="not great, okay or bad"):
        evaluate.read_labels(path)

# --- prompt caching -----------------------------------------------------------------------------

def test_cost_counts_cache_writes_and_reads():
    from sieve.llm import cost
    # Sonnet $2 / $10 per MTok: 1,000 uncached + 2,500 written (1.25x) + 0 read, 500 out
    assert cost("claude-sonnet-5-5", 1000, 500, 2500, 0) == pytest.approx((1000 + 3125) * 2e-6 + 500 * 1e-5)
    # the same prompt read from cache (0.1x)
    assert cost("claude-sonnet-5-5", 1000, 500, 0, 2500) == pytest.approx((1000 + 250) * 2e-6 + 500 * 1e-5)


def test_parser_marks_the_system_prompt_for_caching():
    from types import SimpleNamespace

    from sieve.llm import AnthropicParser

    sent = {}

    async def create(**kwargs):
        sent.update(kwargs)
        usage = SimpleNamespace(input_tokens=900, output_tokens=50, cache_creation_input_tokens=0,
                                cache_read_input_tokens=2400)
        text = SimpleNamespace(type="text", text='{"passes": true, "website_matches_listing": true, "reason": "ok"}')
        return SimpleNamespace(content=[text], stop_reason="end_turn", usage=usage)

    from sieve.filter import Verdict
    parser = AnthropicParser("claude-sonnet-5-5", "test-key-not-real", Verdict, 300, cache_system=True)
    parser.client = SimpleNamespace(messages=SimpleNamespace(create=create))
    out = asyncio.run(parser("RUBRIC TEXT", "evidence"))
    assert sent["system"] == [{"type": "text", "text": "RUBRIC TEXT", "cache_control": {"type": "ephemeral"}}]
    assert (out.cache_read_tokens, out.parsed.passes) == (2400, True)
    assert out.usage()["cache_read_tokens"] == 2400


def test_first_classify_call_runs_alone_to_write_the_cache(con):
    events = []

    class Ordered(FakeClassifier):
        async def __call__(self, system, prompt):
            events.append("start")
            await asyncio.sleep(0.01)
            events.append("end")
            return await super().__call__(system, prompt)

    classify(con, Ordered({}))
    assert events[:2] == ["start", "end"]        # call 1 finished before call 2 started
