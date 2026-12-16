"""Stages 6-8 on fake companies: the cut, Apollo enrichment through a fake API (hard rule 1:
never enrich a company that wasn't kept), the cache, the credit cap, first lines and their
tone checks, leads.csv and report.md. No network."""

import asyncio
import csv
import json

import httpx
import pytest

from sieve import cache, db
from sieve.config import load_campaign
from sieve.cut import cut, kept_ids
from sieve.enrich import (
    ApolloClient,
    CreditCapReached,
    NotKept,
    avoided,
    credits_charged,
    enrich_company,
    enrich_pending,
    pending,
    pick_person,
)
from sieve.export import LEAD_COLUMNS, kept_leads, write_leads
from sieve.llm import Budget, Completion
from sieve.personalize import (
    STRUCTURES,
    FirstLine,
    Signal,
    check_detail,
    check_line,
    strongest_signal,
    write_first_lines,
)
from sieve.report import build_report

TITLES = ["owner", "president", "founder", "ceo", "general manager"]
MAPS = "https://www.google.com/maps/place/?q=place_id:FAKE"


def campaign(threshold=60, target=2):
    c = load_campaign("example")
    return c.model_copy(update={"score_threshold": threshold, "target_count": target})


@pytest.fixture
def con(tmp_path):
    connection = db.connect(tmp_path / "enrich.duckdb")
    for cid, score, reviews in (("top.example", 85, 50), ("mid.example", 65, 300), ("tie.example", 65, 20),
                                ("low.example", 40, 90)):
        answers = [{"question": "phone_complaint_reviews", "answer": "yes", "quote": "Nobody ever answers the phone there.",
                    "url": MAPS, "reason": None, "model_answer": "yes", "dropped": None}]
        connection.execute("INSERT INTO companies (company_id, name, domain, city, review_count, place_ids) "
                           "VALUES (?, ?, ?, 'Exampleton', ?, [])", [cid, f"Fake {cid}", cid, reviews])
        connection.execute("INSERT INTO scores (company_id, answers, dropped_quotes, score, fit, timing, band, "
                           "score_breakdown, signals, confidence, needs_review, scored_at) VALUES "
                           "(?, ?, 0, ?, 40, 20, 'okay', ?, ['phone_complaint_reviews'], 'high', false, ?)",
                           [cid, json.dumps(answers), score, f"fake breakdown = {score}", db.now()])
    yield connection
    connection.close()


# --- stage 6 ---------------------------------------------------------------------------------

def test_cut_keeps_top_target_count_at_or_above_threshold(con):
    counts = cut(con, campaign(threshold=60, target=2))
    assert counts == {"scored": 4, "at_threshold": 3, "kept": 2}
    assert kept_ids(con) == ["top.example", "mid.example"]          # tie broken by review count
    reasons = dict(con.execute("SELECT company_id, reason FROM cut_list").fetchall())
    assert reasons["tie.example"] == "over target_count (2)"
    assert reasons["low.example"] == "below the threshold of 60"


# --- stage 7: a fake Apollo --------------------------------------------------------------------

class FakeApollo:
    def __init__(self, rate_limit_once=False):
        self.requests: list[httpx.Request] = []
        self.rate_limit_once = rate_limit_once

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["x-api-key"] == "test-key-not-real"
        if self.rate_limit_once:
            self.rate_limit_once = False
            return httpx.Response(429, headers={"retry-after": "1"}, json={})
        path, params = request.url.path, request.url.params
        if path.endswith("/mixed_people/api_search"):
            domain = params.get("q_organization_domains_list[]")
            if domain == "mid.example":
                return httpx.Response(200, json={"people": [], "total_entries": 0})
            return httpx.Response(200, json={"total_entries": 2, "people": [
                {"id": "p-mgr", "first_name": "Sam", "last_name_obfuscated": "Ex***e", "title": "Office Manager", "has_email": True},
                {"id": "p-own", "first_name": "Jane", "last_name_obfuscated": "Ex***e", "title": "Owner", "has_email": True},
            ]})
        if path.endswith("/people/match"):
            assert params["reveal_personal_emails"] == "false" and params["reveal_phone_number"] == "false"
            if params["id"] == "p-none":
                return httpx.Response(200, json={"person": {"match_confidence": "none"}})
            return httpx.Response(200, json={"person": {"id": params["id"], "first_name": "Jane", "last_name": "Example",
                                                        "title": "Owner", "email": "jane@top.example",
                                                        "email_status": "verified", "match_confidence": "high"}})
        return httpx.Response(404)

    def client(self) -> ApolloClient:
        return ApolloClient(httpx.AsyncClient(transport=httpx.MockTransport(self.handler)), "test-key-not-real",
                            retry_wait_s=0)


def run(con, fake, cap=60):
    run_id = db.start_run(con, "enrich", "example", True, 0.0)
    return asyncio.run(enrich_pending(con, run_id, fake.client(), campaign(), cap))


def test_enrich_refuses_companies_that_were_not_kept(con):
    """Hard rule 1: never call an enrichment provider for a company not scored and kept."""
    cut(con, campaign(target=2))
    fake = FakeApollo()
    run_id = db.start_run(con, "enrich", "example", True, 0.0)
    for cid in ("tie.example", "low.example", "never-scored.example"):
        with pytest.raises(NotKept):
            asyncio.run(enrich_company(con, run_id, fake.client(), cid, cid, TITLES, 60))
    assert fake.requests == []                                    # no call reached Apollo
    assert {c for c, _ in pending(con)} == {"top.example", "mid.example"}


def test_enrich_before_any_cut_refuses_everything(con):
    fake = FakeApollo()
    run_id = db.start_run(con, "enrich", "example", True, 0.0)
    with pytest.raises(NotKept):
        asyncio.run(enrich_company(con, run_id, fake.client(), "top.example", "top.example", TITLES, 60))
    assert fake.requests == []


def test_search_then_match_one_person_and_log_credits(con):
    cut(con, campaign(target=2))
    fake = FakeApollo()
    counts, errors = run(con, fake)
    assert errors == []
    assert counts["enriched"] == 2 and counts["verified"] == 1 and counts["no_person"] == 1 and counts["credits"] == 1
    search = fake.requests[0]
    assert search.method == "POST" and search.url.params.get_list("person_titles[]") == campaign().enrich.titles
    match = next(r for r in fake.requests if r.url.path.endswith("/people/match"))
    assert match.url.params["id"] == "p-own"                       # the owner, not the office manager
    row = con.execute("SELECT status, first_name, last_name, email, email_status, credits FROM contacts "
                      "WHERE company_id = 'top.example'").fetchone()
    assert row == ("verified", "Jane", "Example", "jane@top.example", "verified", 1)
    assert con.execute("SELECT sum(credits) FROM spend WHERE provider = 'apollo'").fetchone()[0] == 1
    assert avoided(con) == {"scored_not_enriched": 2, "sourced_not_enriched": 2}


def test_rerun_uses_the_cache_and_costs_nothing(con):
    cut(con, campaign(target=2))
    run(con, FakeApollo())
    con.execute("DELETE FROM contacts")                           # force a second pass over the same companies
    fake = FakeApollo()
    counts, _ = run(con, fake)
    assert fake.requests == [] and counts["credits"] == 0
    assert cache.get(con, "apollo", "mixed_people/api_search",
                     {"domain": "WWW.Top.Example", "titles": list(reversed(campaign().enrich.titles))}) is not None


def test_credit_cap_stops_before_the_next_match(con):
    cut(con, campaign(target=2))
    fake = FakeApollo()
    counts, errors = run(con, fake, cap=0)
    assert counts["credits"] == 0 and any("cap" in e for e in errors)
    assert not any(r.url.path.endswith("/people/match") for r in fake.requests)


def test_rate_limit_is_retried_once(con):
    cut(con, campaign(target=1))
    fake = FakeApollo(rate_limit_once=True)
    counts, errors = run(con, fake)
    assert errors == [] and counts["verified"] == 1


def test_credit_and_person_rules():
    assert credits_charged({"person": {"match_confidence": "none"}}) == 0
    assert credits_charged({"person": None}) == 0
    assert credits_charged({"person": {"match_confidence": "low", "email": None}}) == 1
    assert pick_person([], TITLES) is None
    people = [{"id": "a", "title": "Founder", "has_email": False}, {"id": "b", "title": "General Manager", "has_email": True}]
    assert pick_person(people, TITLES)["id"] == "b"                # an email beats a better title
    with pytest.raises(CreditCapReached):
        raise CreditCapReached("x")


# --- stage 8 -----------------------------------------------------------------------------------

REVIEW_SIG = Signal("phone_complaint_reviews", "phone_complaint_reviews", "Nobody ever answers the phone there.",
                    MAPS, "review")


@pytest.mark.parametrize("line,problem", [
    ("Noticed a few reviews mention trouble reaching the office, which is common when everyone is on jobs.", None),
    ("Saw your office closes at 4:30. Who catches the calls after that?", None),
    ("We will revolutionize your phones", "hype"),
    ("Great news!", "hype"),
    ("A review says nobody ever answers the phone there, ouch.", "repeats words"),
    (" ".join(["word"] * 21), "21 words"),
])
def test_first_line_checks(line, problem):
    result = check_line(line, REVIEW_SIG)
    assert (result is None) if problem is None else (problem in result)


def test_strongest_signal_prefers_the_highest_timing_signal_with_evidence():
    c = load_campaign("example")
    answers = [{"question": "phone_complaint_reviews", "answer": "yes", "quote": "Nobody answers.", "url": MAPS},
               {"question": "phone_only_booking", "answer": "yes", "quote": "Call to book.", "url": "https://x.example/"}]
    sig = strongest_signal(c, ["phone_complaint_reviews", "phone_only_booking"], answers, [])
    assert (sig.name, sig.source) == ("phone_complaint_reviews", "review")
    hired = strongest_signal(c, ["hiring_phone_staff", "phone_complaint_reviews"], answers,
                             [("HVAC Dispatcher", "https://jobs.example/1")])
    assert (hired.name, hired.quote, hired.source) == ("hiring_phone_staff", "HVAC Dispatcher", "job")


class FakeWriter:
    def __init__(self, lines):
        self.lines = list(lines)
        self.prompts = []

    async def __call__(self, system, prompt):
        assert "Never shame the owner" in system
        self.prompts.append(prompt)
        line = self.lines.pop(0)
        line, detail = line if isinstance(line, tuple) else (line, "")
        return Completion(None, "claude-haiku-5-5", 300, 30, "end_turn", FirstLine(first_line=line, detail=detail))


def test_rejected_line_is_retried_with_the_problem_named(con):
    run_id = db.start_run(con, "export", "example", True, 0.0)
    fake = FakeWriter(["A review says nobody ever answers the phone there.",
                       "Noticed a few reviews mention calls going unanswered, which is common when the team is on jobs."])
    done, errors = asyncio.run(write_first_lines(con, run_id, [("top.example", "Fake top", "Exampleton", REVIEW_SIG)],
                                                 "claude-haiku-5-5", fake, Budget(1.0)))
    assert (done, errors) == (1, []) and len(fake.prompts) == 2
    assert "repeats words from the review" in fake.prompts[1]
    line = con.execute("SELECT line FROM first_lines WHERE company_id = 'top.example'").fetchone()[0]
    assert line.startswith("Noticed a few reviews")


def test_line_that_fails_twice_is_left_empty(con):
    run_id = db.start_run(con, "export", "example", True, 0.0)
    fake = FakeWriter(["Amazing results guaranteed!", "Amazing results guaranteed!"])
    done, errors = asyncio.run(write_first_lines(con, run_id, [("top.example", "Fake top", None, REVIEW_SIG)],
                                                 "claude-haiku-5-5", fake, Budget(1.0)))
    assert done == 0 and len(errors) == 1
    assert con.execute("SELECT line FROM first_lines").fetchone()[0] == ""


FACTS = "Exampleton. Fake Air has served Exampleton for 30 years and installs heat pumps and boilers."


@pytest.mark.parametrize("line,detail,problem", [
    ("Running installs around town keeps a crew busy. Who answers the phone meanwhile?", "heat pumps",
     "doesn't mention"),
    ("After 30 years in Exampleton, who answers the phone while the crew is out?", "30 years", None),
    ("Who answers the phone while the crew is out?", "", "no company detail"),
    ("After 40 years, who answers the phone?", "40 years", "isn't in the company facts"),
])
def test_detail_check(line, detail, problem):
    result = check_detail(line, detail, FACTS)
    assert (result is None) if problem is None else (problem in result)


def test_review_lines_get_different_structures_details_and_openers(con):
    run_id = db.start_run(con, "export", "example", True, 0.0)
    fake = FakeWriter([("After 30 years in Exampleton, who answers the phone while the crew is out?", "30 years"),
                       ("After 30 years in Exampleton, who picks up during the busy season?", "Exampleton"),
                       ("Quick question: with boilers in season, who returns calls in Exampleton?", "boilers")])
    items = [("a.example", "Fake A", "Exampleton", REVIEW_SIG, FACTS), ("b.example", "Fake B", "Exampleton", REVIEW_SIG, FACTS)]
    done, errors = asyncio.run(write_first_lines(con, run_id, items, "claude-haiku-5-5", fake, Budget(1.0), concurrency=1))
    assert (done, errors) == (2, [])
    assert STRUCTURES[0] in fake.prompts[0] and STRUCTURES[1] in fake.prompts[1]
    assert "opens with the same words as another line" in fake.prompts[2]
    lines = [r[0] for r in con.execute("SELECT line FROM first_lines ORDER BY company_id").fetchall()]
    assert lines[1].startswith("Quick question")


def test_leads_csv_and_report(con, tmp_path):
    cut(con, campaign(target=2))
    run(con, FakeApollo())
    con.execute("INSERT INTO first_lines VALUES ('top.example', 'phone_complaint_reviews', 'Fake first line.', NULL, "
                "'claude-haiku-5-5', 0.0001, ?)", [db.now()])
    leads = kept_leads(con, campaign())
    path = tmp_path / "leads.csv"
    write_leads(leads, path)
    rows = list(csv.DictReader(path.open()))
    assert list(rows[0]) == LEAD_COLUMNS and len(rows) == 2
    top = rows[0]
    assert (top["company"], top["contact_name"], top["email"], top["email_status"], top["first_line"]) == \
        ("Fake top.example", "Jane Example", "jane@top.example", "verified", "Fake first line.")
    assert top["strongest_quote"] == "Nobody ever answers the phone there." and top["quote_url"] == MAPS
    assert rows[1]["email"] == "" and rows[1]["email_status"] == "no contact found"
    report = build_report(con, campaign())
    assert "| Kept (stage 6) | 2 |" in report and "| Verified email | 1 |" in report
    assert "Scored but never enriched: 2" in report and "| Apollo credits | 1 |" in report
