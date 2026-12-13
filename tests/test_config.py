"""Campaign loading: the example is valid, and broken files name the field to fix."""

import shutil

import pytest
import yaml

from sieve.config import CAMPAIGNS_DIR, ConfigError, load_campaign


@pytest.fixture
def campaigns(tmp_path):
    shutil.copy(CAMPAIGNS_DIR / "example.yaml", tmp_path / "example.yaml")
    shutil.copy(CAMPAIGNS_DIR / "example.rubric.md", tmp_path / "example.rubric.md")
    return tmp_path


def write_variant(campaigns, change) -> None:
    data = yaml.safe_load((campaigns / "example.yaml").read_text())
    change(data)
    (campaigns / "broken.yaml").write_text(yaml.safe_dump(data))


def test_example_loads_with_rubric():
    c = load_campaign("example")
    assert c.name == "example"
    assert c.points.timing_cap == 60
    assert "## Questions" in c.rubric_text
    assert c.source.jobs.max_items_per_search == 20  # 40 total over 2 queries x 1 location


def test_pilot_shrinks_to_one_search():
    c = load_campaign("example").piloted()
    maps = c.source.google_maps
    assert maps.locations == ["Austin, TX, USA"]
    assert maps.search_terms == ["dentist"]
    assert maps.max_per_search == 10
    assert c.source.jobs.queries == ["dental receptionist"]
    assert c.source.jobs.max_items == 10
    assert c.limits.max_apify_usd_per_run == 0.60


def test_wrong_type_names_the_field(campaigns):
    write_variant(campaigns, lambda d: d["source"]["google_maps"].update(max_per_search="lots"))
    with pytest.raises(ConfigError, match=r"source\.google_maps\.max_per_search"):
        load_campaign("broken", campaigns)


def test_typo_key_is_an_error(campaigns):
    write_variant(campaigns, lambda d: d.update(target_cout=5))
    with pytest.raises(ConfigError, match="target_cout"):
        load_campaign("broken", campaigns)


def test_timing_needs_a_cap(campaigns):
    write_variant(campaigns, lambda d: d["points"]["timing"].pop("cap"))
    with pytest.raises(ConfigError, match=r"points\.timing.*cap"):
        load_campaign("broken", campaigns)


def test_bands_must_be_ordered(campaigns):
    write_variant(campaigns, lambda d: d["bands"].update(okay=90))
    with pytest.raises(ConfigError, match="bands"):
        load_campaign("broken", campaigns)


def test_missing_rubric(campaigns):
    write_variant(campaigns, lambda d: d.update(rubric="nope.md"))
    with pytest.raises(ConfigError, match="nope.md"):
        load_campaign("broken", campaigns)


def test_unknown_campaign_lists_known(campaigns):
    with pytest.raises(ConfigError, match="Known campaigns: example"):
        load_campaign("missing", campaigns)
