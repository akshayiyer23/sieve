"""Async Apify client: start an actor run, poll it, read its dataset and what it cost.

Every run is started with maxTotalChargeUsd, so Apify itself stops charging at the cap. The
actual cost is the run's usageTotalUsd, read again a few seconds after the run ends, because
Apify's docs say the first response after completion can still show preliminary costs.
"""

from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass, field

import httpx

API = "https://api.apify.com/v2"
TERMINAL = {"SUCCEEDED", "FAILED", "TIMED-OUT", "ABORTED"}
DEFAULT_TIER = "FREE"  # the most expensive tier, used when the plan can't be read


class ApifyError(Exception):
    """An Apify call or run failed. `usd` is what the run cost before it failed, if known."""

    def __init__(self, message: str, usd: float = 0.0, run_id: str | None = None):
        super().__init__(message)
        self.usd = usd
        self.run_id = run_id


@dataclass
class RunResult:
    run_id: str
    status: str
    items: list[dict]
    usd: float
    charged_events: dict[str, int] = field(default_factory=dict)


def actor_path(actor_id: str) -> str:
    """compass/crawler-google-places -> compass~crawler-google-places (Apify's URL form)."""
    return actor_id.replace("/", "~")


def event_prices(actor: dict, tier: str) -> dict[str, float]:
    """Price per event for this tier, from the actor's current pay-per-event pricing."""
    infos = actor.get("pricingInfos") or []
    if not infos:
        return {}
    events = (infos[-1].get("pricingPerEvent") or {}).get("actorChargeEvents") or {}
    prices: dict[str, float] = {}
    for name, ev in events.items():
        tiered = ev.get("eventTieredPricingUsd") or {}
        entry = tiered.get(tier) or tiered.get(DEFAULT_TIER)
        if entry is not None:
            prices[name] = float(entry["tieredEventPriceUsd"])
        elif ev.get("eventPriceUsd") is not None:
            prices[name] = float(ev["eventPriceUsd"])
    return prices


def min_charge(actor: dict) -> float:
    """The lowest maxTotalChargeUsd the actor accepts (pricingInfos[-1].minimalMaxTotalChargeUsd).

    Apify refuses to start a run whose cap is below it (max-total-charge-usd-below-minimum).
    """
    infos = actor.get("pricingInfos") or []
    return float((infos[-1].get("minimalMaxTotalChargeUsd") or 0.0) if infos else 0.0)


def start_events(actor: dict) -> int:
    """apify-actor-start is charged once per GB of run memory (at least once).

    Runs use the actor's default memory (defaultRunOptions.memoryMbytes), since sieve doesn't set it.
    """
    mb = (actor.get("defaultRunOptions") or {}).get("memoryMbytes") or 1024
    return max(1, math.ceil(mb / 1024))


@dataclass
class ActorPricing:
    prices: dict[str, float]   # price per event for this tier
    min_cap_usd: float         # lowest maxTotalChargeUsd the actor accepts
    start_events: int          # apify-actor-start events charged per run


class ApifyClient:
    def __init__(
        self,
        token: str | None,
        http: httpx.AsyncClient | None = None,
        poll_wait_s: int = 60,
        settle_s: float = 10.0,
    ):
        self.token = token
        self.http = http or httpx.AsyncClient(timeout=httpx.Timeout(90.0))
        self.poll_wait_s = poll_wait_s
        self.settle_s = settle_s

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    async def _get(self, path: str, **params) -> dict:
        r = await self.http.get(f"{API}{path}", params=params, headers=self._headers())
        if r.status_code >= 400:
            raise ApifyError(f"GET {path} returned {r.status_code}: {r.text[:300]}")
        return r.json()

    async def user_tier(self) -> str:
        """The account's pricing tier (plan.tier), or FREE when there's no token or no tier."""
        if not self.token:
            return DEFAULT_TIER
        data = (await self._get("/users/me"))["data"]
        return ((data.get("plan") or {}).get("tier") or DEFAULT_TIER).upper()

    async def actor_pricing(self, actor_id: str, tier: str) -> ActorPricing:
        """Prices, minimum run cap and start events from the actor's public info."""
        actor = (await self._get(f"/acts/{actor_path(actor_id)}"))["data"]
        return ActorPricing(event_prices(actor, tier), min_charge(actor), start_events(actor))

    async def run_actor(
        self, actor_id: str, run_input: dict, max_total_charge_usd: float, timeout_s: int = 3600
    ) -> RunResult:
        """Start a run with a hard spend cap, wait for it, and return its items and cost."""
        r = await self.http.post(
            f"{API}/acts/{actor_path(actor_id)}/runs",
            params={"maxTotalChargeUsd": round(max_total_charge_usd, 4), "timeout": timeout_s},
            json=run_input,
            headers=self._headers(),
        )
        if r.status_code >= 400:
            raise ApifyError(f"starting {actor_id} returned {r.status_code}: {r.text[:300]}")
        run = r.json()["data"]
        run_id = run["id"]

        while run["status"] not in TERMINAL:
            run = (await self._get(f"/actor-runs/{run_id}", waitForFinish=self.poll_wait_s))["data"]

        if self.settle_s:
            await asyncio.sleep(self.settle_s)
            run = (await self._get(f"/actor-runs/{run_id}"))["data"]
        usd = float(run.get("usageTotalUsd") or 0.0)
        charged = run.get("chargedEventCounts") or {}

        if run["status"] != "SUCCEEDED":
            raise ApifyError(
                f"{actor_id} run {run_id} ended {run['status']}: {run.get('statusMessage') or ''}",
                usd=usd,
                run_id=run_id,
            )
        items = await self._dataset_items(run["defaultDatasetId"])
        return RunResult(run_id=run_id, status=run["status"], items=items, usd=usd, charged_events=charged)

    async def _dataset_items(self, dataset_id: str, page: int = 1000) -> list[dict]:
        items: list[dict] = []
        offset = 0
        while True:
            r = await self.http.get(
                f"{API}/datasets/{dataset_id}/items",
                params={"clean": "true", "format": "json", "offset": offset, "limit": page},
                headers=self._headers(),
            )
            if r.status_code >= 400:
                raise ApifyError(f"dataset {dataset_id} returned {r.status_code}")
            batch = r.json()
            items.extend(batch)
            if len(batch) < page:
                return items
            offset += page

    async def aclose(self) -> None:
        await self.http.aclose()
