"""Campaign config: load campaigns/<name>.yaml and its rubric, validate with pydantic.

A broken config fails to load with an error that names the file and the field to fix. Unknown
keys are errors too, so a typo can't silently fall back to a default.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

ROOT = Path(__file__).resolve().parents[2]
CAMPAIGNS_DIR = ROOT / "campaigns"


class ConfigError(Exception):
    """A campaign file is missing or invalid. The message names the field to fix."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GoogleMapsSource(_Strict):
    actor_id: str
    search_terms: list[str] = Field(min_length=1)
    locations: list[str] = Field(min_length=1)
    max_per_search: int = Field(gt=0)
    max_reviews: int = Field(ge=0)
    reviews_sort: str = "newest"
    language: str = "en"


class JobsSource(_Strict):
    actor_id: str
    queries: list[str] = Field(min_length=1)
    locations: list[str] = Field(min_length=1)
    country: str = "US"
    max_items: int = Field(gt=0)

    @property
    def max_items_per_search(self) -> int:
        """The total is split evenly across every query x location search (at least 1 each)."""
        return max(1, self.max_items // (len(self.queries) * len(self.locations)))


class Source(_Strict):
    google_maps: GoogleMapsSource
    jobs: JobsSource | None = None


class Scrape(_Strict):
    max_pages: int = Field(gt=0)
    page_hints: list[str]                    # in priority order
    timeout_s: float = Field(gt=0)
    booking_widgets: list[str] = []          # host names whose embeds mean online booking


class Categories(_Strict):
    """Google Maps categoryName rules, applied by the stage 4 rule filter (never at the source)."""

    allow: list[str] = []                            # kept as is
    allow_if_mentions: dict[str, list[str]] = {}     # kept only if the name or site mentions a term


class Filter(_Strict):
    min_reviews: int = Field(ge=0)
    categories: Categories = Categories()
    exclude_name_patterns: list[str] = []
    answering_vendors: list[str] = []
    franchise_patterns: list[str] = []
    allowed_states: list[str] = Field(min_length=1)


class Conflict(_Strict):
    """Two rubric answers that can't both be yes. If they are, `zero` earns 0 and the row is
    flagged for review with `reason`."""

    if_yes: list[str] = Field(min_length=2)
    zero: str
    reason: str
    # Optional settling: if `settle` is set, the conflict is settled instead of flagged unless
    # that question's quote matches `review_if_quote_matches`. Settling sets `settle` to "no",
    # so `zero` keeps its points and the row doesn't need review.
    settle: str | None = None
    review_if_quote_matches: str | None = None


class Points(_Strict):
    fit: dict[str, int]
    timing: dict[str, int]
    disqualifiers: list[str] = []
    # A signal named like a rubric question earns its points on "yes". `answers` maps a signal
    # to a different answer instead, e.g. phone_only_booking: "true_online_booking = no".
    answers: dict[str, str] = {}
    labels: dict[str, str] = {}              # signal -> text in the score breakdown
    conflicts: list[Conflict] = []
    # Groups of signals that measure the same thing: only the first one earned (in the order
    # listed) scores, so one piece of evidence isn't counted twice.
    exclusive: list[list[str]] = []
    # question -> regex a yes quote from a page must match (case-insensitive), so the quote is
    # the evidence the rubric asks for. Review quotes are exempt.
    quote_patterns: dict[str, str] = {}

    @field_validator("quote_patterns")
    @classmethod
    def _patterns_compile(cls, v: dict[str, str]) -> dict[str, str]:
        import re

        for q, pattern in v.items():
            try:
                re.compile(pattern)
            except re.error as e:
                raise ValueError(f"{q}: not a valid regex: {e}") from e
        return v

    @field_validator("answers")
    @classmethod
    def _answer_form(cls, v: dict[str, str]) -> dict[str, str]:
        for signal, rule in v.items():
            parts = [p.strip() for p in rule.split("=")]
            if len(parts) != 2 or parts[1] not in ("yes", "no", "no_evidence"):
                raise ValueError(f"{signal}: write it as '<question> = yes|no|no_evidence', not {rule!r}")
        return v

    @field_validator("timing")
    @classmethod
    def _timing_has_cap(cls, v: dict[str, int]) -> dict[str, int]:
        if "cap" not in v:
            raise ValueError("timing needs a 'cap' (the most timing points a company can get)")
        return v

    @property
    def timing_cap(self) -> int:
        return self.timing["cap"]


class Bands(_Strict):
    great: int
    okay: int

    @model_validator(mode="after")
    def _ordered(self) -> Bands:
        if self.okay >= self.great:
            raise ValueError("okay must be lower than great")
        return self


class Models(_Strict):
    filter: str
    summary: str
    classify: str
    personalize: str


class Limits(_Strict):
    max_llm_usd_per_run: float = Field(ge=0)
    max_apify_usd_per_run: float = Field(ge=0)
    max_apollo_credits_per_run: int = Field(ge=0)


class Pilot(_Strict):
    location: str
    search_term: str
    max_places: int = Field(gt=0)
    max_reviews: int = Field(ge=0)
    job_query: str | None = None
    job_location: str | None = None
    max_jobs: int = Field(default=10, gt=0)
    max_apollo_credits: int = Field(default=3, ge=0)
    max_usd: float = Field(gt=0)


class Enrich(_Strict):
    provider: str
    titles: list[str] = Field(min_length=1)
    per_company: int = Field(default=1, gt=0)
    # Open search (domain only, 0 credits) for companies the title search missed. A person is
    # matched only if their title contains one of these words; matches are capped separately.
    fallback_titles: list[str] = Field(default_factory=list)
    fallback_max_credits: int = Field(default=0, ge=0)


class Output(_Strict):
    dir: str
    google_sheet: str | None = None    # planned, not wired up yet: nothing reads it


class Campaign(_Strict):
    name: str
    client: str
    offer: str
    rubric: str
    target_count: int = Field(gt=0)
    score_threshold: int = Field(ge=0, le=100)
    bands: Bands
    source: Source
    scrape: Scrape
    filter: Filter
    points: Points
    models: Models
    limits: Limits
    pilot: Pilot
    enrich: Enrich
    output: Output

    rubric_text: str = Field(default="", exclude=True)

    def piloted(self) -> Campaign:
        """The same campaign shrunk to the pilot block: one town, one term, a few places."""
        p = self.pilot
        maps = self.source.google_maps.model_copy(
            update={
                "search_terms": [p.search_term],
                "locations": [p.location],
                "max_per_search": p.max_places,
                "max_reviews": p.max_reviews,
            }
        )
        jobs = None
        if self.source.jobs and p.job_query:
            jobs = self.source.jobs.model_copy(
                update={
                    "queries": [p.job_query],
                    "locations": [p.job_location or self.source.jobs.locations[0]],
                    "max_items": p.max_jobs,
                }
            )
        limits = self.limits.model_copy(
            update={
                "max_apify_usd_per_run": min(self.limits.max_apify_usd_per_run, p.max_usd),
                "max_llm_usd_per_run": min(self.limits.max_llm_usd_per_run, p.max_usd),
                "max_apollo_credits_per_run": min(
                    self.limits.max_apollo_credits_per_run, p.max_apollo_credits
                ),
            }
        )
        return self.model_copy(
            update={
                "source": self.source.model_copy(update={"google_maps": maps, "jobs": jobs}),
                "limits": limits,
            }
        )


def _format_errors(path: Path, err: ValidationError) -> str:
    lines = [f"{path.name} is invalid:"]
    for e in err.errors():
        field = ".".join(str(part) for part in e["loc"]) or "(top level)"
        lines.append(f"  {field}: {e['msg']}")
    return "\n".join(lines)


def load_campaign(name: str, campaigns_dir: Path = CAMPAIGNS_DIR) -> Campaign:
    """Load and validate campaigns/<name>.yaml plus its rubric file."""
    path = campaigns_dir / f"{name}.yaml"
    if not path.exists():
        known = sorted(p.stem for p in campaigns_dir.glob("*.yaml"))
        raise ConfigError(f"No campaign file {path}. Known campaigns: {', '.join(known) or 'none'}")
    try:
        raw = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise ConfigError(f"{path.name} is not valid YAML: {e}") from e
    if not isinstance(raw, dict):
        raise ConfigError(f"{path.name} must be a YAML mapping of keys to values")
    try:
        campaign = Campaign.model_validate(raw)
    except ValidationError as e:
        raise ConfigError(_format_errors(path, e)) from e
    rubric_path = campaigns_dir / campaign.rubric
    if not rubric_path.exists():
        raise ConfigError(f"{path.name}: rubric: file {rubric_path.name} not found next to it")
    campaign.rubric_text = rubric_path.read_text()
    return campaign
