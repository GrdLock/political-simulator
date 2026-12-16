from typing import Literal

from pydantic import Field

from .common import Chamber, Contract, CountryId, LeverValue, VoteChoice

BillStage = Literal[
    "drafted", "introduced", "referred", "committee_markup", "committee_vote", "scheduled",
    "floor_debate", "floor_vote", "other_chamber", "conference", "presented", "signed", "vetoed",
    "override_vote", "enacted", "died",
]
LawStatus = Literal["active", "struck", "repealed", "partially_struck"]


class StageEvent(Contract):
    stage: BillStage
    month: int
    chamber: Chamber | None = None
    note: str = ""


class Amendment(Contract):
    id: str
    sponsor_id: str
    text: str
    adopted: bool
    month: int
    chamber: Chamber


class DebateExcerpt(Contract):
    speaker_id: str
    speaker_name: str
    faction: str
    stance: Literal["for", "against", "mixed"]
    text: str


class FactionTally(Contract):
    faction: str
    yea: int = 0
    nay: int = 0
    abstain: int = 0


class Vote(Contract):
    id: str
    country: CountryId
    chamber: Chamber
    stage: Literal["committee", "cloture", "floor", "override", "confirmation", "leadership", "budget"]
    bill_id: str | None = None
    subject: str
    month: int
    member_votes: dict[str, VoteChoice]
    rationales: dict[str, str] = Field(default_factory=dict)
    """Sampled members only."""
    contested_member_ids: list[str] = Field(default_factory=list)
    """Members whose vote was decided by an LLM instead of the pre-score."""
    tally: list[FactionTally] = Field(default_factory=list)
    yeas: int
    nays: int
    threshold: float
    """Share of votes cast that was required to pass."""
    result: Literal["passed", "failed"]


class LeverChange(Contract):
    """A compiled lever movement (spec's `from`/`to` are named from_value/to_value)."""

    lever_id: str
    from_value: LeverValue
    to_value: LeverValue
    phase_in_years: float = Field(default=1.0, ge=0, le=10)
    struck_month: int | None = None
    """Set when a court strikes just this provision."""


class CompiledBill(Contract):
    bill_id: str
    lever_changes: list[LeverChange]
    budget_impact_estimate: float
    """Annual deficit change at full phase-in, % of GDP (+ = larger deficit)."""
    validation_errors: list[str] = Field(default_factory=list)


class Bill(Contract):
    id: str
    country: CountryId
    title: str
    sponsor_id: str
    cosponsors: list[str] = Field(default_factory=list)
    origin_chamber: Chamber = "house"
    text: str
    summary: str = ""
    catalog_refs: list[str] = Field(default_factory=list)
    constitutional_tags: list[str] = Field(default_factory=list)
    committee: str = ""
    is_budget: bool = False
    stage: BillStage
    history: list[StageEvent] = Field(default_factory=list)
    amendments: list[Amendment] = Field(default_factory=list)
    vote_ids: list[str] = Field(default_factory=list)
    debate: list[DebateExcerpt] = Field(default_factory=list)
    compiled: CompiledBill | None = None
    introduced_month: int
    died_reason: str = ""


class CourtHistoryItem(Contract):
    case_id: str
    month: int
    ruling: str
    summary: str = ""


class Law(Contract):
    id: str
    country: CountryId
    bill_id: str | None
    """None for laws created by executive order (see `source`)."""
    source: Literal["bill", "executive_order"] = "bill"
    title: str
    summary: str = ""
    text: str = ""
    enacted_month: int
    effective_month: int
    """First month lever changes begin to phase in (implementation lag)."""
    ended_month: int | None = None
    """Month the law was struck or repealed."""
    lever_changes: list[LeverChange]
    budget_impact_estimate: float = 0.0
    constitutional_tags: list[str] = Field(default_factory=list)
    status: LawStatus = "active"
    court_history: list[CourtHistoryItem] = Field(default_factory=list)


class ExecutiveOrder(Contract):
    id: str
    country: CountryId
    president_id: str
    title: str
    text: str
    month: int
    law_id: str
    """The Law record (source='executive_order') that carries its lever changes."""
