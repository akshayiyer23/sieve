"""Setup checks: modules import, the public example config is complete, the sample CSV is fake."""

import csv
import importlib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]

MODULES = [
    "cli", "config", "db", "spend", "apify", "source", "dedup", "scrape", "filter", "classify",
    "verify", "score", "cut", "cache", "enrich", "personalize", "export", "report", "evaluate",
]

REQUIRED_KEYS = {
    "name", "client", "offer", "rubric", "target_count", "score_threshold", "bands", "source",
    "scrape", "filter", "points", "models", "limits", "pilot", "enrich", "output",
}


@pytest.mark.parametrize("name", MODULES)
def test_module_imports_and_has_docstring(name):
    module = importlib.import_module(f"sieve.{name}")
    assert module.__doc__ and module.__doc__.strip()


def test_example_config_has_every_section():
    config = yaml.safe_load((ROOT / "campaigns" / "example.yaml").read_text())
    assert config.keys() >= REQUIRED_KEYS
    assert (ROOT / "campaigns" / config["rubric"]).exists()
    assert config["pilot"]["max_usd"] <= 0.60


def test_sample_output_is_fake_and_complete():
    with open(ROOT / "examples" / "sample-output.csv") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 5
    for column in ("score", "band", "confidence", "score_breakdown", "quote_1", "quote_1_url",
                   "dropped_quotes", "contact_email", "first_line"):
        assert column in rows[0]
    for row in rows:
        assert row["domain"].endswith(".example")
        assert "(FAKE)" in row["company"]
