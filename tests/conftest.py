"""A fake Apify API served from saved fixtures, so no test touches the network."""

import json
from pathlib import Path

import httpx
import pytest

from sieve.apify import ApifyClient

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str):
    return json.loads((FIXTURES / name).read_text())


class FakeApify:
    """Routes Apify API calls to fixture data and records every request."""

    def __init__(self, tier: str = "FREE", fail_actor: str | None = None, run_usd: float = 0.05):
        self.tier = tier
        self.fail_actor = fail_actor
        self.run_usd = run_usd
        self.requests: list[httpx.Request] = []
        self.runs: dict[str, dict] = {}

    @property
    def started_runs(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == "POST" and r.url.path.endswith("/runs")]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/v2/users/me":
            return httpx.Response(200, json={"data": {"plan": {"id": "Personal", "tier": self.tier}}})
        if path == "/v2/acts/compass~crawler-google-places":
            return httpx.Response(200, json=fixture("actor_maps.json"))
        if path in ("/v2/acts/misceres~indeed-scraper",):
            return httpx.Response(200, json=fixture("actor_indeed.json"))
        if request.method == "POST" and path.endswith("/runs"):
            actor = path.split("/")[3]
            run_id = f"run{len(self.runs) + 1}"
            failed = self.fail_actor is not None and self.fail_actor in actor
            self.runs[run_id] = {"actor": actor, "polls": 0, "failed": failed}
            return httpx.Response(201, json={"data": {"id": run_id, "status": "READY"}})
        if path.startswith("/v2/actor-runs/"):
            run_id = path.rsplit("/", 1)[1]
            run = self.runs[run_id]
            run["polls"] += 1
            status = "RUNNING" if run["polls"] == 1 else ("FAILED" if run["failed"] else "SUCCEEDED")
            return httpx.Response(200, json={"data": {
                "id": run_id, "status": status, "defaultDatasetId": f"ds-{run_id}",
                "usageTotalUsd": self.run_usd, "chargedEventCounts": {"apify-actor-start": 1},
            }})
        if path.startswith("/v2/datasets/"):
            run_id = path.split("/")[3].removeprefix("ds-")
            if int(request.url.params.get("offset", "0")) > 0:
                return httpx.Response(200, json=[])
            name = "maps_items.json" if "google-places" in self.runs[run_id]["actor"] else "indeed_items.json"
            return httpx.Response(200, json=fixture(name))
        return httpx.Response(404, json={"error": f"unexpected {request.method} {path}"})

    def client(self, token: str | None = "test-token") -> ApifyClient:
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        return ApifyClient(token, http=http, poll_wait_s=0, settle_s=0)


@pytest.fixture
def fake_apify():
    return FakeApify()
