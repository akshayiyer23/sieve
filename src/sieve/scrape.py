"""Stage 3, scrape and summarize.

In: deduped companies with a website. Out: page texts, regex facts and a short summary.
For each company: the homepage plus up to max_pages - 1 same-site pages whose link matches a
page hint (in the config's priority order), fetched with async httpx, one retry on a timeout,
connection error, 429 or 5xx. robots.txt is respected. Plain text comes from selectolax.
Regex facts need no model, and each one keeps its matched text and URL. They are evidence for
the stage 5 rubric questions, never an answer or a score on their own.
Then a cheap model writes a factual summary using only the scraped text, within the LLM cap.
A site with no page text gets no model call; a reply that refuses ("I can't write a summary
because the website text is empty") is not stored as a summary. Both are marked in
`summary_skipped`, so classify never sees them and the company is flagged `empty_scrape`.
Companies already scraped are skipped, so a re-run costs nothing.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from selectolax.lexbor import LexborHTMLParser

from sieve import db
from sieve.config import Filter, Scrape
from sieve.dedup import normalize_domain
from sieve.llm import Budget, Completion, worst_case
from sieve.spend import CapExceeded

USER_AGENT = "Mozilla/5.0 (compatible; sieve/0.1; +https://github.com/akshayiyer23/sieve)"
ROBOTS_AGENT = "sieve"
THIN_CHARS = 500                 # less text than this across all pages: status "thin"
MAX_PAGE_CHARS = 200_000
SUMMARY_CHARS_PER_PAGE = 4_000
SUMMARY_MAX_CHARS = 12_000
# The summarizer's replies when it has nothing usable: empty text, a sign-in page, another business.
REFUSAL_RE = re.compile(r"\b(?:can't|can not|cannot|unable to) write\b.{0,40}\bsummary\b", re.I | re.S)
SNIPPET = 70                     # characters of context kept on each side of a regex match
MAX_PER_FACT = 3                 # distinct matches kept per fact per company

SKIP_EXT = re.compile(r"\.(pdf|jpe?g|png|gif|webp|svg|zip|docx?|xlsx?|mp4|mp3)$", re.IGNORECASE)
DROP_TAGS = ["script", "style", "noscript", "svg", "template", "iframe"]
# A space goes before every block-level tag, then text nodes are joined with no separator, so
# "<b>24</b>/7" reads "24/7" while "<p>A</p><p>B</p>" still reads "A B".
BLOCK_TAG = re.compile(
    r"<(/?(?:p|div|li|br|hr|h[1-6]|td|th|tr|table|ul|ol|dl|dt|dd|section|header|footer|nav|"
    r"article|aside|main|address|form|button|label|option|select|blockquote|figure|figcaption)\b)",
    re.IGNORECASE,
)

# Regex facts. Each is evidence for stage 5, which decides what it means.
HAS_24_7 = re.compile(
    r"\b24\s*/\s*7\b|\b24\s*(?:-|\s)?hours?\b|\baround[- ]the[- ]clock\b|\bafter[- ]hours\b"
    r"|\b365 days\b",
    re.IGNORECASE,
)
SELLS_EMERGENCY = re.compile(r"\bemergenc(?:y|ies)\b", re.IGNORECASE)
ONLINE_BOOKING = re.compile(
    r"\b(?:book|schedule|request)\s+(?:an?\s+|your\s+)?(?:appointment|service|visit)\s+online\b"
    r"|\b(?:book|schedule)\s+(?:an?\s+|your\s+)?(?:appointment|visit)\b"
    r"|\b(?:book|schedule)\s+(?:online|now)\b|\bonline\s+(?:booking|scheduling)\b",
    re.IGNORECASE,
)


@dataclass
class Page:
    url: str
    kind: str
    status: int | None = None
    title: str | None = None
    text: str = ""
    error: str | None = None
    refs: list[str] = field(default_factory=list)       # embed URLs: script, iframe, link, a
    links: list[tuple[str, str]] = field(default_factory=list)  # (absolute url, anchor text)


@dataclass
class Fact:
    fact: str
    value: str | None
    matched_text: str
    url: str
    found_in: str = "text"


@dataclass
class SiteResult:
    status: str                  # ok | thin | blocked | failed
    pages: list[Page]
    facts: list[Fact]
    error: str | None = None

    @property
    def chars(self) -> int:
        return sum(len(p.text) for p in self.pages)


# --- text and links -------------------------------------------------------------------------

def parse_html(html: str, base_url: str) -> tuple[str | None, str, list[str], list[tuple[str, str]]]:
    """(title, plain text, embed refs, links) from one HTML page."""
    tree = LexborHTMLParser(BLOCK_TAG.sub(r" <\1", html))
    title_node = tree.css_first("title")
    title = " ".join(title_node.text().split()) if title_node else None
    refs = [n.attributes.get("src") or "" for n in tree.css("script[src], iframe[src]")]
    links = []
    for a in tree.css("a[href]"):
        href = (a.attributes.get("href") or "").strip()
        refs.append(href)
        links.append((urljoin(base_url, href), " ".join(a.text().split())))
    tree.strip_tags(DROP_TAGS)
    root = tree.body or tree.root
    text = " ".join(root.text(separator="").split()) if root else ""
    return title, text[:MAX_PAGE_CHARS], [r for r in refs if r], links


def same_site(url: str, site: str) -> bool:
    host = normalize_domain(url)
    return host is not None and (host == site or host.endswith("." + site))


def matches_hint(hint: str, path: str, anchor: str) -> bool:
    """A path segment or the link text starts with the hint: /about-us or "About Us", but not
    /resource-center/the-facts-about-oil."""
    h = hint.lower()
    return any(seg.startswith(h) for seg in path.lower().split("/") if seg) or \
        anchor.lower().startswith(h)


def pick_pages(links: list[tuple[str, str]], site: str, hints: list[str], seen: set[str],
               limit: int) -> list[tuple[str, str]]:
    """Up to `limit` same-site links, one per page hint, in the hints' priority order.

    For each hint the link with the shortest path wins, so /services/ beats
    /services/ac-replacement/.
    """
    candidates = []
    for url, anchor in links:
        url = urldefrag(url).url
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not same_site(url, site):
            continue
        if SKIP_EXT.search(parsed.path) or url.rstrip("/") in seen:
            continue
        candidates.append((url, parsed.path, anchor))
    candidates.sort(key=lambda c: len(c[1]))
    picked: list[tuple[str, str]] = []
    taken = set(seen)
    for hint in hints:
        if len(picked) >= limit:
            break
        for url, path, anchor in candidates:
            if matches_hint(hint, path, anchor) and url.rstrip("/") not in taken:
                picked.append((url, hint))
                taken.add(url.rstrip("/"))
                break
    return picked


# --- facts ----------------------------------------------------------------------------------

def snippet(text: str, start: int, end: int) -> str:
    """The match with some context, cut at word boundaries. Always a substring of `text`."""
    lo = max(0, start - SNIPPET)
    hi = min(len(text), end + SNIPPET)
    if lo > 0:
        space = text.find(" ", lo, start)
        lo = space + 1 if space != -1 else lo
    if hi < len(text):
        space = text.rfind(" ", end, hi)
        hi = space if space != -1 else hi
    return text[lo:hi].strip()


def word_pattern(term: str) -> re.Pattern:
    return re.compile(r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?![a-z0-9])", re.IGNORECASE)


def _text_facts(name: str, pattern: re.Pattern, page: Page, value: str | None = None,
                skip=None) -> list[Fact]:
    out = []
    for m in pattern.finditer(page.text):
        if skip and skip(page.text, m):
            continue
        out.append(Fact(name, value, snippet(page.text, m.start(), m.end()), page.url))
    return out


def _within(text: str, m: re.Match) -> bool:
    """'within 24 hours' is a response time, not a 24/7 line."""
    return text[max(0, m.start() - 8):m.start()].lower().strip().endswith("within")


def extract_facts(page: Page, filt: Filter, booking_widgets: list[str]) -> list[Fact]:
    facts = _text_facts("has_24_7", HAS_24_7, page, skip=_within)
    facts += _text_facts("sells_emergency", SELLS_EMERGENCY, page)
    facts += _text_facts("online_booking", ONLINE_BOOKING, page)
    for vendor in filt.answering_vendors:
        facts += _text_facts("answering_vendor", word_pattern(vendor), page, value=vendor)
    for chain in filt.franchise_patterns:
        facts += _text_facts("franchise_name", word_pattern(chain), page, value=chain)

    hosts = {(urlparse(r).hostname or "", r) for r in page.refs if r.startswith(("http", "//"))}
    for host, ref in sorted(hosts):
        for vendor in filt.answering_vendors:
            if vendor.replace(" ", "").lower() in host.replace("-", ""):
                facts.append(Fact("answering_vendor", vendor, ref, page.url, "html"))
        for widget in booking_widgets:
            if widget.lower() in host:
                facts.append(Fact("online_booking", widget, ref, page.url, "html"))
    return facts


def keep_distinct(facts: list[Fact]) -> list[Fact]:
    """At most MAX_PER_FACT distinct matches per (fact, value), in page order."""
    kept: list[Fact] = []
    seen: set[tuple] = set()
    counts: dict[tuple, int] = {}
    for f in facts:
        key = (f.fact, f.value)
        if (f.fact, f.value, f.matched_text) in seen or counts.get(key, 0) >= MAX_PER_FACT:
            continue
        seen.add((f.fact, f.value, f.matched_text))
        counts[key] = counts.get(key, 0) + 1
        kept.append(f)
    return kept


# --- fetching -------------------------------------------------------------------------------

class Fetcher:
    def __init__(self, http: httpx.AsyncClient, timeout_s: float, retry_wait_s: float = 1.0):
        self.http = http
        self.timeout_s = timeout_s
        self.retry_wait_s = retry_wait_s

    async def _get(self, url: str) -> httpx.Response:
        return await self.http.get(url, timeout=self.timeout_s, follow_redirects=True,
                                   headers={"User-Agent": USER_AGENT})

    async def get(self, url: str) -> httpx.Response:
        """GET with one retry on a timeout, connection error, 429 or 5xx."""
        try:
            r = await self._get(url)
            if r.status_code != 429 and r.status_code < 500:
                return r
        except (httpx.TimeoutException, httpx.TransportError):
            pass
        if self.retry_wait_s:
            await asyncio.sleep(self.retry_wait_s)
        return await self._get(url)

    async def robots(self, url: str) -> RobotFileParser:
        parsed = urlparse(url)
        rp = RobotFileParser()
        try:
            r = await self.get(f"{parsed.scheme}://{parsed.netloc}/robots.txt")
        except httpx.HTTPError:
            rp.allow_all = True
            return rp
        if r.status_code in (401, 403):
            rp.disallow_all = True
        elif r.status_code >= 400:
            rp.allow_all = True
        else:
            rp.parse(r.text.splitlines())
        return rp

    async def page(self, url: str, kind: str) -> Page:
        page = Page(url=url, kind=kind)
        try:
            r = await self.get(url)
        except httpx.HTTPError as e:
            page.error = f"{type(e).__name__}: {e}"[:300]
            return page
        page.status = r.status_code
        page.url = str(r.url)
        if r.status_code >= 400:
            page.error = f"HTTP {r.status_code}"
            return page
        ctype = r.headers.get("content-type", "")
        if "html" not in ctype:
            page.error = f"not HTML ({ctype or 'no content-type'})"
            return page
        page.title, page.text, page.refs, page.links = parse_html(r.text, page.url)
        return page


def start_url(website: str) -> str:
    """Maps lists some sites as a bare domain: add https:// and a root path."""
    url = website.strip()
    if not re.match(r"https?://", url, re.IGNORECASE):
        url = f"https://{url}"
    return url if urlparse(url).path else url + "/"


async def scrape_site(fetcher: Fetcher, website: str, cfg: Scrape, filt: Filter) -> SiteResult:
    url = start_url(website)
    robots = await fetcher.robots(url)
    if not robots.can_fetch(ROBOTS_AGENT, url):
        return SiteResult("blocked", [], [], "robots.txt disallows the homepage")
    home = await fetcher.page(url, "home")
    if home.error:
        status = "blocked" if home.status in (401, 403) else "failed"
        return SiteResult(status, [home], [], home.error)

    site = normalize_domain(home.url) or normalize_domain(url) or ""
    seen = {url.rstrip("/"), home.url.rstrip("/")}
    allowed = [(u, a) for u, a in home.links if robots.can_fetch(ROBOTS_AGENT, u)]
    picks = pick_pages(allowed, site, cfg.page_hints, seen, cfg.max_pages - 1)
    pages = [home] + list(await asyncio.gather(*(fetcher.page(u, k) for u, k in picks)))
    for page, (link, _) in zip(pages[1:], picks, strict=True):
        if not page.error and not same_site(page.url, site):
            # e.g. /careers redirecting to a job board: not this company's own text.
            page.error = f"redirected off-site to {urlparse(page.url).hostname}"
            page.url, page.title, page.text, page.refs, page.links = link, None, "", [], []
    read = [p for p in pages if not p.error]

    facts: list[Fact] = []
    for p in read:
        facts += extract_facts(p, filt, cfg.booking_widgets)
    status = "ok" if sum(len(p.text) for p in read) >= THIN_CHARS else "thin"
    return SiteResult(status, pages, keep_distinct(facts))


# --- storage --------------------------------------------------------------------------------

def pending_scrapes(con) -> list[tuple[str, str, str]]:
    """(company_id, name, website) for companies with a domain not yet read. Failed ones retry."""
    rows = con.execute(
        """
        SELECT c.company_id, c.name, c.place_ids
        FROM companies c
        LEFT JOIN scrapes s ON s.company_id = c.company_id AND s.status <> 'failed'
        WHERE c.domain IS NOT NULL AND s.company_id IS NULL
        ORDER BY c.company_id
        """
    ).fetchall()
    out = []
    for company_id, name, place_ids in rows:
        site = con.execute(
            "SELECT website FROM places_raw WHERE list_contains(?, place_id) AND website IS NOT NULL "
            "ORDER BY review_count DESC NULLS LAST LIMIT 1",
            [place_ids],
        ).fetchone()
        if site:
            out.append((company_id, name, site[0]))
    return out


def no_website_count(con) -> int:
    return con.execute("SELECT count(*) FROM companies WHERE domain IS NULL").fetchone()[0]


def store_site(con, company_id: str, website: str, result: SiteResult) -> None:
    con.execute("BEGIN")
    con.execute("DELETE FROM pages WHERE company_id = ?", [company_id])
    con.execute("DELETE FROM facts WHERE company_id = ?", [company_id])
    con.execute("DELETE FROM scrapes WHERE company_id = ?", [company_id])
    for p in result.pages:
        con.execute(
            "INSERT OR REPLACE INTO pages VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [company_id, p.url, p.kind, p.status, p.title, p.text or None, p.error, db.now()],
        )
    for f in result.facts:
        con.execute("INSERT INTO facts VALUES (?, ?, ?, ?, ?, ?)",
                    [company_id, f.fact, f.value, f.matched_text, f.url, f.found_in])
    con.execute(
        "INSERT INTO scrapes (company_id, website, status, pages, chars, error, scraped_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [company_id, website, result.status, sum(1 for p in result.pages if not p.error),
         result.chars, result.error, db.now()],
    )
    con.execute("COMMIT")


async def scrape_pending(con, fetcher: Fetcher, cfg: Scrape, filt: Filter,
                         concurrency: int = 8) -> dict[str, int]:
    """Read every pending website and store pages + facts. Returns counts by status."""
    sem = asyncio.Semaphore(concurrency)
    counts: dict[str, int] = {}

    async def one(company_id: str, website: str) -> None:
        async with sem:
            result = await scrape_site(fetcher, website, cfg, filt)
        store_site(con, company_id, website, result)
        counts[result.status] = counts.get(result.status, 0) + 1

    await asyncio.gather(*(one(cid, site) for cid, _, site in pending_scrapes(con)))
    return counts


# --- summaries ------------------------------------------------------------------------------

def pending_summaries(con) -> list[tuple[str, str]]:
    return con.execute(
        "SELECT s.company_id, c.name FROM scrapes s JOIN companies c USING (company_id) "
        "WHERE s.status IN ('ok', 'thin') AND s.summary IS NULL AND s.summary_skipped IS NULL "
        "ORDER BY s.company_id"
    ).fetchall()


def summary_input(con, company_id: str) -> str:
    """Page texts in fetch order (homepage first), trimmed per page and in total."""
    rows = con.execute(
        "SELECT url, text FROM pages WHERE company_id = ? AND text IS NOT NULL "
        "ORDER BY kind = 'home' DESC, url",
        [company_id],
    ).fetchall()
    parts = [f"[{url}]\n{text[:SUMMARY_CHARS_PER_PAGE]}" for url, text in rows]
    return "\n\n".join(parts)[:SUMMARY_MAX_CHARS]


def is_refusal(summary: str | None) -> bool:
    return bool(summary and REFUSAL_RE.search(summary))


def page_text_chars(con, company_id: str) -> int:
    return con.execute("SELECT coalesce(sum(length(trim(text))), 0) FROM pages WHERE company_id = ?",
                       [company_id]).fetchone()[0]


def mark_skipped(con, company_id: str, why: str) -> None:
    con.execute("UPDATE scrapes SET summary = NULL, summary_skipped = ? WHERE company_id = ?", [why, company_id])


def clear_unusable_summaries(con) -> list[str]:
    """Mark stored summaries that are refusals, and read sites with no page text. Their
    classifications were made with that context, so they are deleted and classified again.
    Returns the company_ids whose classification was deleted. Free; does nothing on a re-run."""
    rows = con.execute("SELECT company_id, summary FROM scrapes WHERE summary_skipped IS NULL "
                       "AND status IN ('ok', 'thin') AND (summary IS NOT NULL OR summarized_at IS NOT NULL)").fetchall()
    redo = []
    for company_id, summary in rows:
        if is_refusal(summary):
            why = "refusal"
        elif not page_text_chars(con, company_id):
            why = "empty_scrape"
        else:
            continue
        mark_skipped(con, company_id, why)
        if con.execute("DELETE FROM classifications WHERE company_id = ? RETURNING company_id",
                       [company_id]).fetchall():
            redo.append(company_id)
    return redo


async def summarize_pending(con, run_id: str, summarize, model: str, budget: Budget,
                            max_tokens: int, concurrency: int = 4) -> tuple[int, list[str]]:
    """Summarize every scraped company without a summary. Returns (done, errors).

    Stops before any call that could take the run past its LLM cap.
    """
    sem = asyncio.Semaphore(concurrency)
    done = 0
    errors: list[str] = []
    stop = asyncio.Event()

    async def one(company_id: str, name: str) -> None:
        nonlocal done
        async with sem:
            if stop.is_set():
                return
            text = summary_input(con, company_id)
            if not page_text_chars(con, company_id):
                mark_skipped(con, company_id, "empty_scrape")       # nothing to summarize: no call
                return
            try:
                budget.check(worst := worst_case(model, len(text) + 2_000, max_tokens))
            except CapExceeded as e:
                if not stop.is_set():
                    errors.append(str(e))
                stop.set()
                return
            try:
                out: Completion = await summarize(name, text)
            except Exception as e:  # noqa: BLE001 - one failed call shouldn't stop the others
                budget.add(0.0, worst)
                errors.append(f"{company_id}: {type(e).__name__}: {e}"[:300])
                return
        budget.add(out.usd, worst)
        con.execute(
            "INSERT INTO spend VALUES (?, 'anthropic', ?, ?, NULL, ?, ?)",
            [run_id, f"summary|{company_id}", out.usd,
             json.dumps(out.usage()), db.now()],
        )
        if out.text is None:
            errors.append(f"{company_id}: no summary (stop_reason {out.stop_reason})")
            return
        if is_refusal(out.text):
            mark_skipped(con, company_id, "refusal")
            return
        con.execute(
            "UPDATE scrapes SET summary = ?, summary_model = ?, summary_usd = ?, summarized_at = ? "
            "WHERE company_id = ?",
            [out.text, out.model, out.usd, db.now(), company_id],
        )
        done += 1

    await asyncio.gather(*(one(cid, name) for cid, name in pending_summaries(con)))
    return done, errors
