"""The source command: always shows the plan, never pays without a yes, refuses over-cap plans."""

import pytest
from typer.testing import CliRunner

from sieve import cli, db
from tests.conftest import FakeApify

runner = CliRunner()


@pytest.fixture
def fake(monkeypatch, tmp_path):
    fake = FakeApify()
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(cli, "ApifyClient", lambda token: fake.client(token))
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setenv("APIFY_TOKEN", "test-token")
    return fake


def source(*args, input=None):
    return runner.invoke(cli.app, ["source", "--campaign", "example", "--pilot", *args], input=input)


def test_dry_run_prints_plan_and_calls_nothing(fake):
    result = source("--dry-run")
    assert result.exit_code == 0, result.output
    assert "Planned paid calls" in result.output
    assert "Estimated total: $0.17" in result.output
    assert "Dry run" in result.output
    assert fake.started_runs == []


def test_no_answer_means_no_paid_calls(fake, tmp_path):
    result = source(input="n\n")
    assert result.exit_code == 1
    assert "Planned paid calls" in result.output
    assert fake.started_runs == []
    con = db.connect(tmp_path / "example.pilot.duckdb")
    assert con.execute("SELECT count(*) FROM runs").fetchone()[0] == 0


def test_yes_runs_and_prints_the_funnel(fake):
    result = source("--yes")
    assert result.exit_code == 0, result.output
    assert "Planned paid calls" in result.output  # the plan prints even with --yes
    assert len(fake.started_runs) == 2
    assert "companies after dedup" in result.output
    assert "Apify spent: $0.1000" in result.output


def test_over_cap_refuses_before_any_run(fake, monkeypatch):
    monkeypatch.setattr(cli, "allocate", _always_over)
    result = source("--yes")
    assert result.exit_code == 1
    assert "Refusing to run" in result.output
    assert fake.started_runs == []


def _always_over(calls, budget):
    from sieve.spend import CapExceeded
    raise CapExceeded("Estimated $99.00 is over the cap of $0.50.")


def test_missing_token_stops_a_real_run(fake, monkeypatch):
    monkeypatch.delenv("APIFY_TOKEN")
    result = source("--yes")
    assert result.exit_code == 2
    assert "APIFY_TOKEN" in result.output
    assert fake.started_runs == []


def test_unknown_campaign_is_a_clear_error(fake):
    result = runner.invoke(cli.app, ["source", "--campaign", "nope", "--dry-run"])
    assert result.exit_code == 2
    assert "No campaign file" in result.output
