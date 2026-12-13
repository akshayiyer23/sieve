"""Spend caps and the dry run.

Before any paid call, sieve prices every planned call from the provider's live price list,
prints the plan, refuses to start if the total is over the campaign cap, and asks for
confirmation unless --yes is passed. Each Apify run gets its own share of the cap as
maxTotalChargeUsd, so the runs together can never spend more than the cap.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rich.console import Console
from rich.table import Table


class CapExceeded(Exception):
    """The plan would cost more than the campaign allows. Nothing was run."""


@dataclass
class PlannedCall:
    provider: str
    key: str                       # unique, also the resume key
    description: str
    events: dict[str, int]         # event name -> expected count
    est_usd: float = 0.0
    cap_usd: float = 0.0
    min_cap_usd: float = 0.0       # the provider won't start a run with a lower cap
    payload: dict = field(default_factory=dict)
    actor_id: str = ""
    kind: str = ""


def price(events: dict[str, int], prices: dict[str, float]) -> float:
    """Estimated dollars for these event counts. An event with no price raises, never guesses.

    Apify's synthetic events (apify-actor-start, ...) cost nothing when an actor doesn't list them.
    """
    missing = [e for e in events if e not in prices and not e.startswith("apify-")]
    if missing:
        raise KeyError(f"no price for event(s) {missing}; check the actor's pricing")
    return sum(prices.get(e, 0.0) * n for e, n in events.items())


def allocate(calls: list[PlannedCall], budget_usd: float) -> None:
    """Refuse if the plan is over budget; otherwise give each call a share of the budget.

    Each call first gets the larger of its estimate and the provider's minimum cap. What's left
    of the budget is shared in proportion to the estimates, so the caps add up to the budget.
    """
    total = sum(c.est_usd for c in calls)
    if total > budget_usd:
        raise CapExceeded(
            f"Estimated ${total:.2f} is over the cap of ${budget_usd:.2f}. "
            "Lower the places, reviews or jobs in the campaign, or raise the cap."
        )
    floors = [max(c.est_usd, c.min_cap_usd) for c in calls]
    if sum(floors) > budget_usd + 1e-9:
        raise CapExceeded(
            f"Apify's minimum run caps add up to ${sum(floors):.2f}, over the cap of "
            f"${budget_usd:.2f}, so a run would be refused at start. Raise the cap or plan fewer runs."
        )
    left = budget_usd - sum(floors)
    for c, floor in zip(calls, floors, strict=True):
        c.cap_usd = floor + (left * c.est_usd / total if total else left / len(calls))


def print_plan(
    calls: list[PlannedCall], budget_usd: float, tier: str, skipped: int, console: Console
) -> None:
    table = Table(title="Planned paid calls", show_lines=False)
    table.add_column("#", justify="right")
    table.add_column("Provider")
    table.add_column("Call")
    table.add_column("Expected events")
    table.add_column("Est. $", justify="right")
    table.add_column("Cap $", justify="right")
    for i, c in enumerate(calls, 1):
        events = ", ".join(f"{n:,} {e}" for e, n in c.events.items() if n)
        table.add_row(str(i), c.provider, c.description, events, f"{c.est_usd:.3f}", f"{c.cap_usd:.3f}")
    console.print(table)
    total = sum(c.est_usd for c in calls)
    console.print(
        f"[bold]Estimated total: ${total:.2f}[/bold] of a ${budget_usd:.2f} cap "
        f"(Apify tier {tier}; estimates assume every search returns its maximum)."
    )
    if any(c.min_cap_usd > c.est_usd for c in calls):
        console.print("Cap $ is each run's maxTotalChargeUsd, raised where Apify requires a "
                      "minimum. A run is charged only for the events it produces.")
    if skipped:
        console.print(f"Skipping {skipped} search(es) already finished in an earlier run.")
