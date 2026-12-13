"""sieve command line.

One command per stage plus `run`, `eval` and `report`. Every command takes the campaign name,
--pilot (one town, one search term, about 10 places, about $0.50) and --dry-run (list every
planned paid call with its estimated cost, then stop). The stages are not built yet, so each
command only says so.
"""

import typer

app = typer.Typer(help="Qualify-first enrichment: score every company before you pay to enrich it.")

CAMPAIGN = typer.Argument(..., help="Campaign name: campaigns/<name>.yaml")
PILOT = typer.Option(False, "--pilot", help="One town, one search term, ~10 places (~$0.50).")
DRY_RUN = typer.Option(False, "--dry-run", help="List planned paid calls and costs, then stop.")


def _not_built(stage: str) -> None:
    typer.echo(f"{stage}: not built yet.")
    raise typer.Exit(code=1)


@app.command()
def source(
    campaign: str = CAMPAIGN,
    pilot: bool = PILOT,
    dry_run: bool = DRY_RUN,
    from_csv: str = typer.Option(None, "--from-csv", help="Load companies from a CSV instead."),
) -> None:
    """Stage 1: pull every company in the target area, and tag open job posts."""
    _not_built("source")


@app.command()
def scrape(campaign: str = CAMPAIGN, pilot: bool = PILOT, dry_run: bool = DRY_RUN) -> None:
    """Stages 2-3: dedup, then read each website and write a factual summary."""
    _not_built("scrape")


@app.command(name="filter")
def filter_(campaign: str = CAMPAIGN, pilot: bool = PILOT, dry_run: bool = DRY_RUN) -> None:
    """Stage 4: free rules first, then a cheap model for what the rules can't decide."""
    _not_built("filter")


@app.command()
def score(campaign: str = CAMPAIGN, pilot: bool = PILOT, dry_run: bool = DRY_RUN) -> None:
    """Stage 5: classify against the rubric, check every quote, compute the score in code."""
    _not_built("score")


@app.command()
def cut(campaign: str = CAMPAIGN, pilot: bool = PILOT) -> None:
    """Stage 6: keep the top target_count at or above score_threshold."""
    _not_built("cut")


@app.command()
def enrich(campaign: str = CAMPAIGN, pilot: bool = PILOT, dry_run: bool = DRY_RUN) -> None:
    """Stage 7: find one contact and a verified email, for kept companies only."""
    _not_built("enrich")


@app.command()
def export(campaign: str = CAMPAIGN, pilot: bool = PILOT, dry_run: bool = DRY_RUN) -> None:
    """Stage 8: write first lines, the sequencer CSV and the optional Google Sheet."""
    _not_built("export")


@app.command()
def run(campaign: str = CAMPAIGN, pilot: bool = PILOT, dry_run: bool = DRY_RUN) -> None:
    """Run every stage in order, resuming where the last run stopped."""
    _not_built("run")


@app.command(name="eval")
def eval_(
    campaign: str = CAMPAIGN,
    labels: str = typer.Option(..., "--labels", help="CSV of domain,label,note."),
    holdout: bool = typer.Option(False, "--holdout", help="One run, points table frozen."),
) -> None:
    """Compare hand labels to computed bands: accuracy, confusion matrix, every miss."""
    _not_built("eval")


@app.command()
def report(campaign: str = CAMPAIGN) -> None:
    """Write report.md: funnel, enrichments avoided, dropped quotes, cost per qualified."""
    _not_built("report")
