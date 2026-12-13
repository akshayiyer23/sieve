"""Stage 2: normalization, exact-match merging, and exact-name job tagging."""

import pytest

from sieve.dedup import merge_places, normalize_domain, normalize_name, normalize_phone, tag_hiring


@pytest.mark.parametrize("url,expected", [
    ("https://www.Example-Comfort.example/contact?x=1", "example-comfort.example"),
    ("example-comfort.example", "example-comfort.example"),
    ("http://shop.example-comfort.example:8080/", "shop.example-comfort.example"),
    ("https://www.facebook.com/sampleair", None),
    ("https://m.facebook.com/sampleair", None),
    ("https://www.yelp.com/biz/sample", None),
    ("https://sites.google.com/view/sample", None),
    ("https://www.angi.com/companylist/sample", None),
    ("", None),
    (None, None),
    ("not a url", None),
])
def test_normalize_domain(url, expected):
    assert normalize_domain(url) == expected


@pytest.mark.parametrize("phone,expected", [
    ("(609) 555-0101", "6095550101"),
    ("+1 609.555.0101", "6095550101"),
    ("16095550101", "6095550101"),
    ("555-0101", None),
    ("+44 20 7946 0000", None),
    (None, None),
])
def test_normalize_phone(phone, expected):
    assert normalize_phone(phone) == expected


@pytest.mark.parametrize("name,expected", [
    ("Smith & Sons Heating, LLC.", "smith and sons heating"),
    ("Placeholder HVAC, Inc.", "placeholder hvac"),
    ("Café Cooling Co", "cafe cooling"),
    ("Example's Heating & Air", "examples heating and air"),
    ("Example\\'s Heating & Air", "examples heating and air"),  # escaped quote seen on Indeed
    ("", None),
])
def test_normalize_name(name, expected):
    assert normalize_name(name) == expected


def place(pid, name, website=None, phone=None, reviews=0):
    return {"place_id": pid, "name": name, "website": website, "phone": phone, "review_count": reviews}


def test_merges_by_domain_and_phone_transitively():
    companies = merge_places([
        place("p1", "Example Comfort", "https://www.example-comfort.example", "609-555-0101", 140),
        place("p2", "Example Comfort 2", "example-comfort.example", "609-555-0199", 12),
        place("p3", "Sample Air", "https://facebook.com/sampleair", "+1 609 555 0199", 30),
    ])
    assert len(companies) == 1
    c = companies[0]
    assert c["company_id"] == "example-comfort.example"
    assert c["name"] == "Example Comfort"  # the listing with the most reviews
    assert c["place_ids"] == ["p1", "p2", "p3"]


def test_similar_names_are_not_merged():
    companies = merge_places([
        place("p4", "Placeholder HVAC", None, "609-555-0300"),
        place("p5", "Placeholder HVAC Co", "placeholder-hvac.example", "609-555-0301"),
    ])
    assert len(companies) == 2


def test_place_without_domain_or_phone_stays_alone():
    companies = merge_places([place("p6", "Mystery"), place("p7", "Mystery")])
    assert sorted(c["company_id"] for c in companies) == ["place:p6", "place:p7"]


def test_hiring_tag_is_exact_on_normalized_name():
    companies = merge_places([place("p4", "Placeholder HVAC", None, "609-555-0300")])
    jobs = [
        {"title": "CSR", "company_norm": normalize_name("Placeholder HVAC, Inc."), "url": "u1"},
        {"title": "Dispatcher", "company_norm": normalize_name("Placeholder Heating"), "url": "u2"},
    ]
    assert tag_hiring(companies, jobs) == 1
    assert companies[0]["hiring_titles"] == ["CSR"]
    assert companies[0]["hiring_urls"] == ["u1"]


def test_build_companies_with_no_places(tmp_path):
    from sieve import db
    from sieve.dedup import build_companies

    con = db.connect(tmp_path / "empty.duckdb")
    counts = build_companies(con)
    assert counts["raw_places"] == 0 and counts["companies_after_dedup"] == 0
    con.close()
