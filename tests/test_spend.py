"""Spend: estimates from live prices, refusing over-cap plans, splitting the cap across runs."""

import pytest

from sieve.apify import event_prices
from sieve.spend import CapExceeded, PlannedCall, allocate, price
from tests.conftest import fixture


def test_tiered_prices_use_the_account_tier():
    actor = fixture("actor_maps.json")["data"]
    assert event_prices(actor, "FREE")["place-scraped"] == 0.004
    assert event_prices(actor, "BRONZE")["place-scraped"] == 0.003
    assert event_prices(actor, "UNKNOWN")["place-scraped"] == 0.004  # falls back to FREE
    assert event_prices(actor, "FREE")["apify-actor-start"] == 5e-05


def test_price_refuses_unknown_events():
    with pytest.raises(KeyError, match="mystery"):
        price({"mystery": 3}, {"place-scraped": 0.004})


def calls(*ests):
    return [PlannedCall("apify", f"k{i}", "d", {}, est_usd=e) for i, e in enumerate(ests)]


def test_allocate_splits_the_whole_budget_in_proportion():
    planned = calls(1.0, 3.0)
    allocate(planned, 8.0)
    assert [c.cap_usd for c in planned] == [2.0, 6.0]
    assert all(c.cap_usd >= c.est_usd for c in planned)
    assert sum(c.cap_usd for c in planned) == pytest.approx(8.0)


def test_allocate_refuses_over_cap():
    with pytest.raises(CapExceeded, match=r"\$9.00 is over the cap of \$8.00"):
        allocate(calls(5.0, 4.0), 8.0)


def test_unlisted_apify_synthetic_events_cost_nothing():
    assert price({"result": 10, "apify-actor-start": 1}, {"result": 0.006}) == pytest.approx(0.06)


def test_allocate_raises_caps_to_the_actor_minimum():
    planned = calls(0.11, 0.06)
    planned[0].min_cap_usd = 0.50
    allocate(planned, 0.60)
    assert planned[0].cap_usd >= 0.50
    assert planned[1].cap_usd >= 0.06
    assert sum(c.cap_usd for c in planned) == pytest.approx(0.60)


def test_allocate_refuses_when_minimum_caps_do_not_fit():
    planned = calls(0.11, 0.06)
    planned[0].min_cap_usd = 0.50
    with pytest.raises(CapExceeded, match=r"minimum run caps add up to \$0.56"):
        allocate(planned, 0.50)
