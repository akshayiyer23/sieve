"""Stage 1 end to end on fixtures: plan, price, run with caps, store, dedup, resume."""

import asyncio
import json

import pytest

from sieve import db
from sieve.apify import ApifyError
from sieve.config import load_campaign
from sieve.source import clean_review, finish, load_csv, plan_searches, price_calls, run_searches
from sieve.spend import allocate
from tests.conftest import FIXTURES, FakeApify


@pytest.fixture
def con(tmp_path):
    connection = db.connect(tmp_path / "test.duckdb")
    yield connection
    connection.close()


def pilot():
    return load_campaign("example").piloted()


def test_plan_matches_the_pilot_and_prices_it(fake_apify):
    calls, skipped = plan_searches(pilot(), set())
    assert skipped == 0
    assert [c.kind for c in calls] == ["google_maps", "jobs"]
    maps, jobs = calls
    assert maps.payload == {
        "searchStringsArray": ["dentist"], "locationQuery": "Austin, TX, USA",
        "maxCrawledPlacesPerSearch": 10, "maxReviews": 10, "reviewsSort": "newest", "language": "en",
    }
    assert jobs.payload["maxItemsPerSearch"] == 10
    assert maps.events == {"place-scraped": 10, "apify-actor-start": 1,
                           "place-details-scraped": 10, "review-scraped": 100}

    async def go():
        client = fake_apify.client()
        tier = await price_calls(client, calls)
        await client.aclose()
        return tier

    assert asyncio.run(go()) == "FREE"
    # 10 x 0.004 + 10 x 0.002 + 100 x 0.0005 + 4 starts x 0.00005 (one per GB of 4096 MB)
    assert maps.events["apify-actor-start"] == 4
    assert maps.est_usd == pytest.approx(0.1102)
    assert jobs.est_usd == pytest.approx(0.06)  # the Indeed actor has no start event
    assert "apify-actor-start" not in jobs.events
    assert (maps.min_cap_usd, jobs.min_cap_usd) == (0.5, 0.0)


def run_pilot(con, fake: FakeApify, campaign=None):
    campaign = campaign or pilot()
    calls, _ = plan_searches(campaign, db.finished_searches(con))

    async def go():
        client = fake.client()
        await price_calls(client, calls)
        allocate(calls, campaign.limits.max_apify_usd_per_run)
        run_id = db.start_run(con, "source", campaign.name, True, 0.17)
        spent, errors = await run_searches(con, client, run_id, calls)
        await client.aclose()
        return run_id, spent, errors

    run_id, spent, errors = asyncio.run(go())
    return calls, run_id, spent, errors


def test_every_run_carries_its_spend_cap(con, fake_apify):
    calls, *_ = run_pilot(con, fake_apify)
    started = fake_apify.started_runs
    assert len(started) == 2
    caps = [float(r.url.params["maxTotalChargeUsd"]) for r in started]
    assert all(cap > 0 for cap in caps)
    assert caps[0] >= 0.50  # the Maps actor's minimum run cap
    assert sum(caps) <= 0.60 + 1e-9


def test_source_then_dedup_counts(con, fake_apify):
    _, run_id, spent, errors = run_pilot(con, fake_apify)
    assert errors == []
    assert spent == pytest.approx(0.10)  # 2 runs x the fake run's usageTotalUsd
    counts = finish(con, run_id, spent, errors)
    assert counts["raw_places"] == 5          # the item without a placeId is skipped
    assert counts["companies_after_dedup"] == 3  # p1+p2 (domain) +p3 (phone); p4; p5
    assert counts["job_posts"] == 3
    dates = {r[0] for r in con.execute("SELECT posted_at FROM jobs").fetchall()}
    assert "2026-12-13T12:00:00.000Z" in dates  # from postingDateParsed; postedAt is null
    assert counts["companies_hiring"] == 2    # "Placeholder Heating" matches nothing

    status, logged = con.execute("SELECT status, counts FROM runs WHERE run_id = ?", [run_id]).fetchone()
    assert status == "success"
    assert json.loads(logged)["companies_after_dedup"] == 3

    hiring = dict(con.execute("SELECT company_id, hiring_titles FROM companies").fetchall())
    assert hiring["example-comfort.example"] == ["HVAC Dispatcher"]
    assert hiring["phone:6095550300"] == ["Customer Service Representative"]
    assert hiring["placeholder-heating.example"] == []

    reviews = con.execute("SELECT count(*) FROM reviews WHERE place_id = 'FAKE_P1'").fetchone()[0]
    assert reviews == 2


def test_rerun_skips_finished_searches(con, fake_apify):
    run_pilot(con, fake_apify)
    calls, skipped = plan_searches(pilot(), db.finished_searches(con))
    assert calls == [] and skipped == 2


def test_failed_run_is_reported_not_hidden(con):
    fake = FakeApify(fail_actor="indeed")
    _, run_id, spent, errors = run_pilot(con, fake)
    assert len(errors) == 1 and "FAILED" in errors[0]
    counts = finish(con, run_id, spent, errors)
    assert counts["errors"] == 1
    assert con.execute("SELECT status FROM runs WHERE run_id = ?", [run_id]).fetchone()[0] == "partial"
    # The failed search isn't marked finished, so the next run retries it.
    calls, skipped = plan_searches(pilot(), db.finished_searches(con))
    assert [c.kind for c in calls] == ["jobs"] and skipped == 1


def test_run_actor_raises_with_cost_on_failure():
    fake = FakeApify(fail_actor="google-places", run_usd=0.02)

    async def go():
        client = fake.client()
        try:
            await client.run_actor("compass/crawler-google-places", {}, 0.1)
        finally:
            await client.aclose()

    with pytest.raises(ApifyError) as err:
        asyncio.run(go())
    assert err.value.usd == 0.02


def test_from_csv(con):
    run_id = db.start_run(con, "source", "example", False, 0.0)
    assert load_csv(con, FIXTURES / "companies.csv") == 3  # the row with no website or phone is skipped
    counts = finish(con, run_id, 0.0, [])
    assert counts["companies_after_dedup"] == 2


def test_review_br_tags_become_newlines():
    assert clean_review("Clean work,<br>fair price<BR/>done") == "Clean work,\nfair price\ndone"
    assert clean_review(None) is None
