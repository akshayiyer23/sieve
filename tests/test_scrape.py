"""Stage 3 on saved HTML fixtures: page picking, text, regex facts, retries, robots, re-runs,
and the summary step's spend cap. No network: every request goes to a fake web."""

import asyncio

import httpx
import pytest

from sieve import db
from sieve.config import load_campaign
from sieve.dedup import build_companies
from sieve.llm import Budget, Completion
from sieve.scrape import (
    Fetcher,
    Page,
    extract_facts,
    matches_hint,
    parse_html,
    pending_scrapes,
    pending_summaries,
    pick_pages,
    scrape_pending,
    snippet,
    summarize_pending,
)
from sieve.source import store_places
from tests.conftest import FIXTURES

SITES = FIXTURES / "sites"
HTML = "text/html; charset=utf-8"


def site(name: str) -> str:
    return (SITES / name).read_text()


class FakeWeb:
    """Serves fixture pages by URL. `timeouts` makes a URL time out that many times first."""

    def __init__(self):
        comfort = "https://www.example-comfort.example"
        self.routes = {
            f"{comfort}/robots.txt": (200, "text/plain", site("comfort_robots.txt")),
            f"{comfort}/": (200, HTML, site("comfort_home.html")),
            f"{comfort}/services/": (200, HTML, site("comfort_services.html")),
            f"{comfort}/about-us": (200, HTML, site("comfort_about.html")),
            f"{comfort}/careers": (200, HTML, site("comfort_careers.html")),
            f"{comfort}/contact": (200, HTML, site("comfort_contact.html")),
            "https://sample-air.example/": (200, HTML, site("thin_home.html")),
            "https://closed-door.example/robots.txt": (200, "text/plain", "User-agent: *\nDisallow: /\n"),
            "https://closed-door.example/": (200, HTML, site("comfort_home.html")),
            "https://forbidden.example/": (403, HTML, "Access denied"),
            "https://slow.example/": (200, HTML, site("comfort_home.html")),
            "https://down.example/": (200, HTML, site("comfort_home.html")),
        }
        self.timeouts = {"https://slow.example/": 1, "https://down.example/": 2}
        self.requests: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        if self.timeouts.get(url, 0) > 0:
            self.timeouts[url] -= 1
            raise httpx.ReadTimeout("timed out", request=request)
        if url not in self.routes:
            return httpx.Response(404, text="not found")
        status, ctype, body = self.routes[url]
        return httpx.Response(status, headers={"content-type": ctype}, text=body)

    def fetcher(self) -> Fetcher:
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        return Fetcher(http, timeout_s=5, retry_wait_s=0)


def place(pid: str, name: str, website: str | None, phone: str) -> dict:
    return {"placeId": pid, "title": name, "website": website, "phone": phone,
            "categoryName": "HVAC contractor", "totalScore": 4.7, "reviewsCount": 40}


@pytest.fixture
def con(tmp_path):
    connection = db.connect(tmp_path / "scrape.duckdb")
    store_places(connection, "test", "google_maps", [
        place("P1", "Example Comfort Heating & Cooling", "https://www.example-comfort.example/", "609-555-0101"),
        place("P2", "Sample Air", "sample-air.example", "609-555-0102"),
        place("P3", "Closed Door HVAC", "https://closed-door.example/", "609-555-0103"),
        place("P4", "Forbidden Heating", "https://forbidden.example/", "609-555-0104"),
        place("P5", "Slow Cooling", "https://slow.example/", "609-555-0105"),
        place("P6", "Down Heating", "https://down.example/", "609-555-0106"),
        place("P7", "Phone Only Air", None, "609-555-0107"),
    ])
    build_companies(connection)
    yield connection
    connection.close()


def campaign():
    return load_campaign("example")


def hvac_filter():
    """The example campaign's filter with HVAC vendors and chains, for the HVAC fixtures."""
    c = campaign()
    return c.filter.model_copy(update={
        "answering_vendors": ["smith.ai", "ruby"],
        "franchise_patterns": ["one hour heating", "fuelco"],
    })


def scrape_cfg():
    return campaign().scrape.model_copy(update={
        "page_hints": ["services", "about", "careers", "jobs", "contact", "emergency"],
        "booking_widgets": ["servicetitan"],
    })


def run_scrape(con, web: FakeWeb):
    async def go():
        fetcher = web.fetcher()
        counts = await scrape_pending(con, fetcher, scrape_cfg(), hvac_filter())
        await fetcher.http.aclose()
        return counts
    return asyncio.run(go())


def test_text_drops_code_and_keeps_inline_words_together():
    title, text, refs, links = parse_html(site("comfort_home.html"), "https://www.example-comfort.example/")
    assert title == "Example Comfort Heating & Cooling | Exampleton"
    assert "dataLayer" not in text and "color: red" not in text and "enable JavaScript" not in text
    assert "Call us at (609) 555-0101." in text
    assert "https://static.example-cdn.example/site.js" in refs
    assert ("https://www.example-comfort.example/about-us", "About Us") in links


def test_pick_pages_same_site_hints_in_priority_order():
    _, _, _, links = parse_html(site("comfort_home.html"), "https://www.example-comfort.example/")
    picked = pick_pages(links, "example-comfort.example", ["services", "about", "careers", "contact"],
                        {"https://www.example-comfort.example"}, limit=3)
    assert picked == [
        ("https://www.example-comfort.example/services/", "services"),
        ("https://www.example-comfort.example/about-us", "about"),
        ("https://www.example-comfort.example/careers", "careers"),
    ]  # no PDF, no facebook, no mailto/tel, no blog (no hint), fragments dropped


def test_scrape_reads_pages_and_respects_robots(con):
    web = FakeWeb()
    counts = run_scrape(con, web)
    assert counts == {"ok": 2, "thin": 1, "blocked": 2, "failed": 1}

    pages = con.execute(
        "SELECT kind, url FROM pages WHERE company_id = 'example-comfort.example' ORDER BY url"
    ).fetchall()
    # /careers is disallowed by robots.txt, so the next hint (contact) takes its slot.
    assert sorted(k for k, _ in pages) == ["about", "contact", "home", "services"]
    assert "https://www.example-comfort.example/careers" not in web.requests

    status = dict(con.execute("SELECT company_id, status FROM scrapes").fetchall())
    assert status == {
        "example-comfort.example": "ok",
        "sample-air.example": "thin",            # almost no text without JavaScript
        "closed-door.example": "blocked",        # robots.txt disallows everything
        "forbidden.example": "blocked",          # HTTP 403
        "slow.example": "ok",                    # timed out once, then the retry worked
        "down.example": "failed",                # timed out twice
    }
    assert "https://closed-door.example/" not in web.requests  # only its robots.txt was read
    assert web.requests.count("https://slow.example/") == 2


def test_facts_keep_their_matched_text_and_url(con):
    run_scrape(con, FakeWeb())
    rows = con.execute(
        "SELECT fact, value, matched_text, url, found_in FROM facts "
        "WHERE company_id = 'example-comfort.example' ORDER BY fact, url, matched_text"
    ).fetchall()
    facts = {(f, v, found_in) for f, v, _, _, found_in in rows}
    assert ("has_24_7", None, "text") in facts
    assert ("sells_emergency", None, "text") in facts
    assert ("answering_vendor", "smith.ai", "text") in facts
    assert ("franchise_name", "one hour heating", "text") in facts
    assert ("online_booking", None, "text") in facts
    assert ("online_booking", "servicetitan", "html") in facts

    page_text = dict(con.execute("SELECT url, text FROM pages").fetchall())
    for fact, _, matched, url, found_in in rows:
        if found_in == "text":
            assert matched in page_text[url], (fact, matched)  # verbatim, so stage 5 can quote it

    by_fact = {f: m for f, _, m, _, _ in rows}
    assert "After-hours calls" in by_fact["has_24_7"]
    assert "not affiliated with One Hour Heating" in by_fact["franchise_name"]  # context for stage 5
    # "within 24 hours" is a response time, not a 24/7 line.
    assert not any("within 24 hours" in m for f, _, m, _, _ in rows if f == "has_24_7")


def test_vendor_names_match_whole_words_only():
    page = Page(url="https://x.example/", kind="home",
                text="Ask for Ruby at the front desk. Our fuelcorp heating oil and rubyred paint.")
    facts = extract_facts(page, hvac_filter(), [])
    assert [(f.fact, f.value) for f in facts] == [("answering_vendor", "ruby")]


def test_snippet_is_a_substring_cut_at_words():
    text = "word " * 30 + "24/7 emergency line" + " more" * 30
    start = text.index("24/7")
    s = snippet(text, start, start + 4)
    assert s in text and s.startswith("word") and s.endswith("more")


def test_rerun_skips_sites_already_read_and_retries_failures(con):
    run_scrape(con, FakeWeb())
    assert [cid for cid, _, _ in pending_scrapes(con)] == ["down.example"]
    web = FakeWeb()
    web.timeouts = {}
    counts = run_scrape(con, web)
    assert counts == {"ok": 1}
    assert all("down.example" in u for u in web.requests)


def test_phone_only_companies_are_not_scraped(con):
    ids = [cid for cid, _, _ in pending_scrapes(con)]
    assert "phone:6095550107" not in ids and len(ids) == 6


class FakeSummarizer:
    def __init__(self, fail_for: str | None = None):
        self.calls: list[str] = []
        self.fail_for = fail_for

    async def __call__(self, name: str, site_text: str) -> Completion:
        self.calls.append(name)
        if name == self.fail_for:
            raise RuntimeError("API error")
        return Completion(f"{name} repairs heating systems.", "claude-haiku-5-5", 3000, 60, "end_turn")


def summarize(con, summarizer, cap=1.0):
    budget = Budget(cap)
    run_id = db.start_run(con, "scrape", "example", True, 0.0)
    done, errors = asyncio.run(summarize_pending(con, run_id, summarizer, "claude-haiku-5-5", budget, 400))
    return done, errors, budget


def test_summaries_only_for_sites_read_and_spend_is_logged(con):
    run_scrape(con, FakeWeb())
    fake = FakeSummarizer()
    done, errors, budget = summarize(con, fake)
    assert done == 3 and errors == []  # ok + thin sites only; blocked and failed get none
    per_call = (3000 * 0.10 + 60 * 0.50) / 1_000_000
    assert budget.spent_usd == pytest.approx(3 * per_call)
    logged = con.execute("SELECT count(*), sum(usd) FROM spend WHERE provider = 'anthropic'").fetchone()
    assert logged[0] == 3 and logged[1] == pytest.approx(3 * per_call)
    assert pending_summaries(con) == []
    assert summarize(con, FakeSummarizer())[0] == 0  # re-run: nothing left to summarize


def test_summary_stops_before_the_cap(con):
    run_scrape(con, FakeWeb())
    fake = FakeSummarizer()
    done, errors, budget = summarize(con, fake, cap=0.0001)
    assert done == 0 and fake.calls == []
    assert len(errors) == 1 and "cap" in errors[0]
    assert budget.spent_usd <= 0.0001


def test_failed_summary_is_reported_and_retried(con):
    run_scrape(con, FakeWeb())
    done, errors, _ = summarize(con, FakeSummarizer(fail_for="Sample Air"))
    assert done == 2 and len(errors) == 1 and "API error" in errors[0]
    assert [cid for cid, _ in pending_summaries(con)] == ["sample-air.example"]


REFUSAL = ("I can't write a summary because the website text is empty. If you paste the text scraped "
           "from the business's website, I'll write the summary.")


def test_empty_sites_get_no_call_and_refusals_are_not_stored(con):
    run_scrape(con, FakeWeb())
    first, second, third = [cid for cid, _ in pending_summaries(con)]
    con.execute("UPDATE pages SET text = '  ' WHERE company_id = ?", [first])
    names = dict(con.execute("SELECT company_id, name FROM companies").fetchall())

    class Refuses(FakeSummarizer):
        async def __call__(self, name, site_text):
            out = await super().__call__(name, site_text)
            return Completion(REFUSAL, out.model, 3000, 60, "end_turn") if name == names[second] else out

    fake = Refuses()
    done, errors, budget = summarize(con, fake)
    assert names[first] not in fake.calls                       # no page text: no call
    assert done == 1 and errors == [] and budget.spent_usd > 0  # the refusal was paid for, not kept
    rows = dict(con.execute("SELECT company_id, summary_skipped FROM scrapes WHERE company_id IN (?, ?, ?)",
                            [first, second, third]).fetchall())
    assert rows == {first: "empty_scrape", second: "refusal", third: None}
    assert con.execute("SELECT summary FROM scrapes WHERE company_id = ?", [second]).fetchone()[0] is None
    assert pending_summaries(con) == []                         # neither is retried


def test_stored_refusals_are_cleared_and_their_classification_redone(con):
    from sieve.scrape import clear_unusable_summaries

    run_scrape(con, FakeWeb())
    summarize(con, FakeSummarizer())
    first, second, _ = con.execute("SELECT company_id FROM scrapes WHERE summary IS NOT NULL "
                                   "ORDER BY company_id").fetchall()
    con.execute("UPDATE scrapes SET summary = ? WHERE company_id = ?", [REFUSAL, first[0]])
    for cid in (first[0], second[0]):
        con.execute("INSERT INTO classifications (company_id, model, answers, summary, usd, input_tokens, "
                    "output_tokens, run_id, classified_at, rubric_sha) VALUES (?, 'm', '[]', 's', 0, 0, 0, "
                    "'r', ?, 'x')", [cid, db.now()])
    assert clear_unusable_summaries(con) == [first[0]]
    assert con.execute("SELECT summary, summary_skipped FROM scrapes WHERE company_id = ?",
                       [first[0]]).fetchone() == (None, "refusal")
    assert [r[0] for r in con.execute("SELECT company_id FROM classifications").fetchall()] == [second[0]]
    assert clear_unusable_summaries(con) == []                  # a re-run does nothing


def test_hints_match_segment_or_link_text_starts_and_prefer_short_paths():
    assert matches_hint("about", "/about-us/", "")
    assert matches_hint("about", "/x", "About Our Team")
    assert not matches_hint("about", "/resource-center/the-facts-about-oil", "The facts about oil")
    links = [("https://a.example/services/ac-replacement/", "AC replacement"),
             ("https://a.example/services/", "Services")]
    assert pick_pages(links, "a.example", ["services"], set(), 3) == [
        ("https://a.example/services/", "services")]


def test_off_site_redirect_is_not_read(con):
    web = FakeWeb()
    web.routes["https://www.example-comfort.example/careers"] = (200, HTML, "")
    web.routes["https://www.example-comfort.example/robots.txt"] = (404, "text/plain", "")

    def handler(request):
        if str(request.url) == "https://www.example-comfort.example/careers":
            return httpx.Response(302, headers={"location": "https://jobs.board.example/apply?token=x"})
        if str(request.url).startswith("https://jobs.board.example/"):
            return httpx.Response(200, headers={"content-type": HTML}, text=site("comfort_careers.html"))
        return web.handler(request)

    async def go():
        fetcher = Fetcher(httpx.AsyncClient(transport=httpx.MockTransport(handler)), 5, retry_wait_s=0)
        await scrape_pending(con, fetcher, scrape_cfg(), hvac_filter())
        await fetcher.http.aclose()
    asyncio.run(go())
    row = con.execute("SELECT url, text, error FROM pages WHERE kind = 'careers' "
                      "AND company_id = 'example-comfort.example'").fetchone()
    assert row == ("https://www.example-comfort.example/careers", None,
                   "redirected off-site to jobs.board.example")


def test_budget_reserves_calls_in_flight():
    from sieve.spend import CapExceeded

    budget = Budget(0.10)
    budget.check(0.04)
    budget.check(0.04)
    with pytest.raises(CapExceeded):
        budget.check(0.04)          # 0.08 held for two calls in flight
    budget.add(0.01, 0.04)          # one finishes cheaper than its worst case
    budget.check(0.04)
    assert budget.spent_usd == pytest.approx(0.01) and budget.reserved_usd == pytest.approx(0.08)
