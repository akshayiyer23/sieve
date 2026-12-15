"""Stage 4 on fixture companies: one per rule, the model step with a fake judge, the LLM cap,
re-runs and what gets stored. No network."""

import asyncio
import json

import pytest

from sieve import db
from sieve.config import Categories, load_campaign
from sieve.filter import (
    FILTER_SYSTEM,
    MISMATCH_REASON,
    Company,
    Decision,
    Verdict,
    apply_rules,
    counts,
    decide_with_model,
    filter_prompt,
    listing_mismatch,
    load_companies,
    plan,
    state_code,
    store,
)
from sieve.llm import Budget, Completion
from tests.conftest import FIXTURES

FAKE_COMPANIES = json.loads((FIXTURES / "filter_companies.json").read_text())


def hvac_campaign():
    """The example campaign with HVAC-style filter rules and fake brand names."""
    c = load_campaign("example")
    filt = c.filter.model_copy(update={
        "min_reviews": 5,
        "categories": Categories(
            allow=["HVAC contractor", "Heating contractor", "Air conditioning contractor"],
            allow_if_mentions={"Plumber": ["hvac", "heating", "air conditioning"]},
        ),
        "exclude_name_patterns": ["supply", "wholesale", "distributor", "parts", "school",
                                  "institute", "duct", "dryer vent", "chimney"],
        "franchise_patterns": ["one hour heating", "fuelco"],
        "allowed_states": ["NJ", "NY"],
    })
    return c.model_copy(update={"filter": filt})


def company(row: dict, summary: str | None = "Fictional company that repairs heating systems.") -> Company:
    return Company(row["id"], row["name"], row["domain"], row["category"], row["reviews"],
                   row["state"], row["scrape"], summary if row["scrape"] in ("ok", "thin") else None,
                   row["text"], phone=row.get("phone"), city=row.get("city"))


@pytest.mark.parametrize("row", FAKE_COMPANIES, ids=[r["id"] for r in FAKE_COMPANIES])
def test_each_rule(row):
    d = apply_rules(company(row), hvac_campaign().filter)
    assert [d.decision, d.stage, d.rule] == row["expect"]
    assert d.reason


def test_every_rule_that_fires_is_in_the_reason():
    row = {"id": "phone:6095550199", "name": "Fictional Duct Supply", "domain": None,
           "category": "Dryer vent cleaning service", "reviews": 1, "state": "Pennsylvania",
           "scrape": None, "text": ""}
    d = apply_rules(company(row), hvac_campaign().filter)
    assert d.decision == "rejected" and d.rule == "no_website"
    for part in ("no website", "'supply'", "state PA", "1 review,", "'Dryer vent cleaning service'"):
        assert part in d.reason


def test_rules_never_read_site_text_for_franchises():
    """A brand in site text is stage 5 evidence, not a rule (see chain-site.example)."""
    row = next(r for r in FAKE_COMPANIES if r["id"] == "chain-site.example")
    assert "FuelCo" in row["text"]
    assert apply_rules(company(row), hvac_campaign().filter).decision == "pass"


def test_state_codes():
    assert state_code("New Jersey") == "NJ"
    assert state_code("ny") == "NY"
    assert state_code(" ") is None and state_code(None) is None
    assert state_code("Ontario") is None


def test_category_rules_are_skipped_when_none_are_configured():
    row = next(r for r in FAKE_COMPANIES if r["id"] == "oil.example")
    filt = hvac_campaign().filter.model_copy(update={"categories": Categories()})
    assert apply_rules(company(row), filt).decision == "pass"


# --- the model step ---------------------------------------------------------------------------

class FakeJudge:
    def __init__(self, passes: bool = True, fail_for: str | None = None, refuse: bool = False,
                 matches: bool = True):
        self.prompts: list[str] = []
        self.passes, self.fail_for, self.refuse, self.matches = passes, fail_for, refuse, matches

    async def __call__(self, system: str, prompt: str) -> Completion:
        assert system == FILTER_SYSTEM
        self.prompts.append(prompt)
        if self.fail_for and self.fail_for in prompt:
            raise RuntimeError("API error")
        verdict = None if self.refuse else Verdict(passes=self.passes, website_matches_listing=self.matches,
                                                   reason="Mostly a heating company.")
        return Completion(None, "claude-haiku-5-5", 800, 40, "refusal" if self.refuse else "end_turn", verdict)


@pytest.fixture
def con(tmp_path):
    connection = db.connect(tmp_path / "filter.duckdb")
    for row in FAKE_COMPANIES:
        connection.execute(
            "INSERT INTO companies (company_id, name, domain, category, review_count, state, phone) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [row["id"], row["name"], row["domain"], row["category"], row["reviews"], row["state"], row["phone"]])
        if row["scrape"]:
            summary = "Fictional company that repairs heating systems." if row["scrape"] != "failed" else None
            connection.execute(
                "INSERT INTO scrapes (company_id, website, status, pages, chars, scraped_at, summary) "
                "VALUES (?, ?, ?, 1, ?, ?, ?)",
                [row["id"], f"https://{row['domain']}/", row["scrape"], len(row["text"]), db.now(), summary])
        if row["text"]:
            connection.execute(
                "INSERT INTO pages (company_id, url, kind, status, text, fetched_at) VALUES (?, ?, 'home', 200, ?, ?)",
                [row["id"], f"https://{row['domain']}/", row["text"], db.now()])
    yield connection
    connection.close()


def run_filter(con, judge, cap=1.0):
    campaign = hvac_campaign()
    ruled, todo, reused = plan(con, campaign)
    run_id = db.start_run(con, "filter", "example", True, 0.0)
    budget = Budget(cap)
    decided, errors = asyncio.run(decide_with_model(con, run_id, todo, campaign, judge, budget))
    decisions = ruled + reused + decided
    store(con, run_id, decisions)
    return decisions, errors, budget


def test_load_companies_joins_scrape_and_page_text(con):
    by_id = {c.company_id: c for c in load_companies(con)}
    assert by_id["plumb-site.example"].site_text == "Drains, pipes and heating repair. Call 609-555-0105."
    assert by_id["plumb-site.example"].phone == "(609) 555-0105"
    assert by_id["failed.example"].scrape_status == "failed"
    assert by_id["phone:6095550101"].scrape_status is None


def test_model_only_for_what_rules_cant_decide(con):
    judge = FakeJudge(passes=False)
    decisions, errors, budget = run_filter(con, judge)
    assert errors == []
    assert len(judge.prompts) == 3   # plumber mentioned on site only, no state, no category
    by_id = {d.company_id: d for d in decisions}
    for cid in ("plumb-site.example", "nostate.example", "nocat.example"):
        d = by_id[cid]
        assert (d.decision, d.stage, d.model) == ("rejected", "model", "claude-haiku-5-5")
        assert d.reason.endswith("-> Mostly a heating company.")
    assert all("<website_summary>" in p and "<website_text_start>" in p for p in judge.prompts)
    per_call = (800 * 0.10 + 40 * 0.50) / 1_000_000
    assert budget.spent_usd == pytest.approx(3 * per_call)
    logged = con.execute("SELECT count(*), sum(usd) FROM spend WHERE item LIKE 'filter|%'").fetchone()
    assert logged[0] == 3 and logged[1] == pytest.approx(3 * per_call)
    c = counts(decisions, budget.spent_usd)
    assert c["decided_by_model"] == 3 and c["retry"] == 3 and c["pass"] == 3
    assert c["decided_by_rules"] == len(FAKE_COMPANIES) - 3 - 3


def test_every_decision_is_stored_with_stage_and_reason(con):
    run_filter(con, FakeJudge())
    rows = con.execute("SELECT company_id, decision, stage, rule, reason FROM filter_decisions").fetchall()
    assert len(rows) == len(FAKE_COMPANIES)
    assert all(r[1] in ("pass", "rejected", "retry") and r[2] in ("rules", "model") and r[4] for r in rows)
    assert ("chain.example", "rejected", "rules", "franchise_in_name") in [r[:4] for r in rows]


def test_rerun_reuses_model_decisions(con):
    run_filter(con, FakeJudge())
    again = FakeJudge()
    decisions, _, budget = run_filter(con, again)
    assert again.prompts == [] and budget.spent_usd == 0
    assert sum(d.stage == "model" and d.decision == "pass" for d in decisions) == 3


def test_model_stops_before_the_cap(con):
    judge = FakeJudge()
    decisions, errors, budget = run_filter(con, judge, cap=0.0003)
    assert len(judge.prompts) < 3 and budget.spent_usd <= 0.0003
    assert any("cap" in e for e in errors)
    stopped = [d for d in decisions if d.reason == "stopped before the LLM cap"]
    assert stopped and all(d.decision == "retry" for d in stopped)


def test_failed_or_refused_call_is_retry_and_retried_next_run(con):
    decisions, errors, _ = run_filter(con, FakeJudge(fail_for="Stateless Cooling"))
    d = next(d for d in decisions if d.company_id == "nostate.example")
    assert d.decision == "retry" and len(errors) == 1
    again = FakeJudge(refuse=True)
    decisions, errors, _ = run_filter(con, again)
    assert len(again.prompts) == 1 and "Stateless Cooling" in again.prompts[0]
    d = next(d for d in decisions if d.company_id == "nostate.example")
    assert d.decision == "retry" and "refusal" in d.reason


def test_prompt_has_the_question_and_summary():
    row = next(r for r in FAKE_COMPANIES if r["id"] == "plumb-site.example")
    co = company(row)
    d = apply_rules(co, hvac_campaign().filter)
    prompt = filter_prompt(co, hvac_campaign(), d.reason)
    assert "Open question: category 'Plumber': the site mentions 'heating'" in prompt
    assert "<website_summary>\nFictional company that repairs heating systems.\n</website_summary>" in prompt
    assert "Allowed states: NJ, NY" in prompt


def test_counts_separate_rules_model_and_retry():
    ds = [Decision("a", "pass", "rules", None, "x"), Decision("b", "rejected", "model", "model", "y"),
          Decision("c", "retry", "rules", "scrape_failed", "z")]
    c = counts(ds, 0.001)
    assert (c["decided_by_rules"], c["decided_by_model"], c["retry"], c["model_usd"]) == (1, 1, 1, 0.001)


def test_rejected_categories_report(con):
    from sieve.filter import rejected_categories

    run_filter(con, FakeJudge())
    rows = {cat: (n, only) for cat, n, only in rejected_categories(con)}
    # oil.example: rejected for its category alone. plumb-none.example: Plumber with no mention.
    assert rows == {"Heating oil supplier": (1, 1), "Plumber": (1, 1)}
    fired = con.execute("SELECT rules_fired FROM filter_decisions WHERE company_id = 'phone:6095550101'").fetchone()[0]
    assert fired == ["no_website"]



# --- the website vs listing check ---------------------------------------------------------------

def listing(text: str, phone: str | None = "(718) 555-0199", name: str = "Fakeville Air Conditioning Services",
            city: str | None = "Staten Island", state: str = "New York") -> Company:
    return Company("fakeair.example", name, "fakeair.example", "HVAC contractor", 49, state, "ok",
                   "Fictional summary.", text, phone=phone, city=city, postal_code="10301")


def test_phone_on_the_site_matches():
    assert listing_mismatch(listing("Call us: 718.555.0199 for service.")) is None


def test_name_and_town_match_without_phone():
    assert listing_mismatch(listing("Fakeville Air Conditioning serves Staten Island homes.")) is None
    assert listing_mismatch(listing("Fakeville AC, licensed in New York.")) is None   # state name counts


def test_other_town_and_phone_go_to_the_model():
    why = listing_mismatch(listing("Fakeville Air Conditioning, serving Sampletown, CA. Call 310-555-0100."))
    assert why and "the listing's phone" in why and "its town, ZIP or state" in why


def test_generic_name_words_dont_count_as_a_name_match():
    why = listing_mismatch(listing("Heating and air conditioning services in Staten Island.",
                                   name="Fakeville Heating & Air Conditioning"))
    assert why and "the business name" in why


def test_unread_sites_are_not_checked():
    co = listing("anything")
    co.scrape_status = "failed"
    assert listing_mismatch(co) is None


def test_model_rejects_a_mismatched_site_with_the_fixed_reason(con):
    con.execute("UPDATE pages SET text = 'Serving Sampletown, CA since 1990.' WHERE company_id = 'pass.example'")
    decisions, errors, _ = run_filter(con, FakeJudge(matches=False))
    d = next(d for d in decisions if d.company_id == "pass.example")
    assert (d.decision, d.stage, d.rule) == ("rejected", "model", "website_mismatch")
    assert d.reason.startswith(MISMATCH_REASON + ":")
    # The other model questions (category, state) don't get the mismatch rule.
    other = next(d for d in decisions if d.company_id == "nostate.example")
    assert other.rule == "model"


def test_model_decision_is_not_reused_for_a_different_question(con):
    run_filter(con, FakeJudge())
    con.execute("UPDATE pages SET text = 'Serving Sampletown, CA since 1990.' WHERE company_id = 'pass.example'")
    again = FakeJudge()
    run_filter(con, again)
    assert len(again.prompts) == 1 and "may not match the Google Maps listing" in again.prompts[0]
