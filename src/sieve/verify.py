"""Stage 5b, the quote check, in code.

In: the classifier's answers and the company's own evidence: scraped page text, review texts,
and booking embeds found in page HTML. Out: checked answers.
Quotes and evidence are compared after normalizing whitespace, curly vs straight quotes and
case. A `yes` whose quote isn't found becomes `no_evidence`, and the dropped quote is kept with
its reason so the run can count them. A quote found at a different URL than the one cited
keeps its answer, with the URL corrected to where the quote really is.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MIN_QUOTE_WORDS = 2          # a one-word "quote" would match almost any page

_QUOTE_CHARS = str.maketrans({
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"', "″": '"',
})
_WS = re.compile(r"\s+")


def normalize(text: str) -> str:
    return _WS.sub(" ", text.translate(_QUOTE_CHARS)).strip().lower()


def clean_quote(quote: str) -> str:
    """The model sometimes wraps a quote in quote marks; those aren't part of the evidence."""
    return normalize(quote).strip(" \"'")


@dataclass
class Source:
    url: str
    kind: str                # page | review | embed
    text: str                # normalized

    @classmethod
    def of(cls, url: str, kind: str, text: str) -> Source:
        return cls(url, kind, normalize(text or ""))


@dataclass
class Checked:
    question: str
    answer: str              # yes | no | no_evidence, after the check
    quote: str | None
    url: str | None
    reason: str | None
    model_answer: str        # what the model said
    dropped: str | None = None    # why a yes was dropped


def find_quote(quote: str, sources: list[Source], cited_url: str | None) -> Source | None:
    """The source holding the quote, preferring the URL the model cited.

    Falls back to comparing with every space removed: text extraction can glue words that
    sat in separate tags ("HoursMon to Fri" on the page, "Hours Mon to Fri" in the quote).
    Every other character must still match in order."""
    q = clean_quote(quote)
    ordered = sorted(sources, key=lambda s: s.url != cited_url)
    found = next((s for s in ordered if q in s.text), None)
    if found:
        return found
    q_tight = q.replace(" ", "")
    return next((s for s in ordered if q_tight in s.text.replace(" ", "")), None)


def check_answer(question: str, answer: dict, sources: list[Source], pattern: str | None = None) -> Checked:
    said = answer.get("answer", "no_evidence")
    quote, url, reason = answer.get("quote"), answer.get("url"), answer.get("reason")
    if said != "yes":
        return Checked(question, said, None, None, reason, said)
    if not quote or not quote.strip():
        return Checked(question, "no_evidence", None, None, reason, said, "no quote given")
    found = find_quote(quote, sources, url)
    if not found:
        return Checked(question, "no_evidence", quote, url, reason, said,
                       "quote not found in this company's pages or reviews")
    # An embed URL is one "word"; anything else that short would match almost any page.
    if found.kind != "embed" and len(clean_quote(quote).split()) < MIN_QUOTE_WORDS:
        return Checked(question, "no_evidence", quote, url, reason, said, "quote too short to check")
    if pattern and found.kind == "page" and not re.search(pattern, quote, re.IGNORECASE):
        return Checked(question, "no_evidence", quote, found.url, reason, said,
                       "quote isn't the evidence this question needs (points.quote_patterns)")
    return Checked(question, "yes", quote, found.url, reason, said)


def check_all(answers: dict[str, dict], questions: list[str], sources: list[Source],
              patterns: dict[str, str] | None = None) -> list[Checked]:
    """Every rubric question, in rubric order. A question the model skipped is no_evidence."""
    patterns = patterns or {}
    return [check_answer(q, answers.get(q) or {"answer": "no_evidence"}, sources, patterns.get(q))
            for q in questions]
