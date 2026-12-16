from typing import Literal

from pydantic import Field

from .common import Chamber, Contract, CountryId


class Committee(Contract):
    id: str
    name: str
    chamber: Chamber
    chair_id: str | None = None
    member_ids: list[str] = Field(default_factory=list)


class Institutions(Contract):
    president_id: str | None = None
    vice_president_id: str | None = None
    leadership: dict[str, str] = Field(default_factory=dict)
    """speaker, house_majority_leader, senate_majority_leader -> politician id."""
    committees: dict[str, Committee] = Field(default_factory=dict)
    congress_number: int = 1
    shutdown_active: bool = False
    budget_year_passed: int = -1
    """Last sim-year index with an enacted budget."""


class JusticeOpinion(Contract):
    id: str
    case_id: str
    justice_id: str
    kind: Literal["majority", "concurrence", "dissent"]
    vote: Literal["uphold", "strike", "partial"]
    text: str


class CourtCase(Contract):
    id: str
    country: CountryId
    name: str
    law_id: str
    question: str
    constitutional_tags: list[str]
    filed_month: int
    decided_month: int | None = None
    stage: Literal["petition", "granted", "denied", "decided"]
    cert_votes: list[str] = Field(default_factory=list)
    ruling: Literal["uphold", "strike", "partial"] | None = None
    vote_split: tuple[int, int] | None = None
    """(majority, minority)."""
    struck_levers: list[str] = Field(default_factory=list)
    opinions: list[JusticeOpinion] = Field(default_factory=list)
    majority_summary: str = ""
    dissent_summary: str = ""
    cited_precedents: list[str] = Field(default_factory=list)


class Precedent(Contract):
    id: str
    country: CountryId
    case_id: str
    case_name: str
    month: int
    tags: list[str]
    holding: str


class RaceResult(Contract):
    seat: str
    winner_id: str
    winner_name: str
    winner_party: str
    winner_faction: str
    vote_shares: dict[str, float]
    """candidate label -> share."""
    incumbent_won: bool | None = None


class ElectionResult(Contract):
    id: str
    country: CountryId
    month: int
    kind: Literal["house", "senate", "president"]
    phase: Literal["primary", "general"]
    turnout: float
    """0-1"""
    popular_vote: dict[str, float]
    """Faction id (locked mode) or party id (open mode) -> share."""
    seats_before: dict[str, int] = Field(default_factory=dict)
    seats_after: dict[str, int] = Field(default_factory=dict)
    races: list[RaceResult] = Field(default_factory=list)
    summary: str = ""
