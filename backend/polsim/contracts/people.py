from typing import Literal

from pydantic import Field

from .common import Contract, CountryId, PartyId, VoterLean

PoliticianRole = Literal["representative", "senator", "president", "vice_president", "former"]


class DistrictProfile(Contract):
    name: str
    region: int
    urban_share: float
    median_income: float
    senior_share: float
    lean: dict[str, float]
    """Voter lean shares: R, D, L, I."""


class Politician(Contract):
    id: str
    country: CountryId
    name: str
    role: PoliticianRole
    party: PartyId
    faction: str
    district_profile: DistrictProfile
    ideology_vector: dict[str, float]
    """IdeologyAxis -> [-1, 1]."""
    ambition: float
    approval: float
    """0-100."""
    age: int
    bio: str = ""
    interests: list[str] = Field(default_factory=list)
    """Interest-group pressures."""
    memory_summary: str = ""
    senate_class: int | None = None
    term_ends_month: int | None = None
    terms_served: int = 0
    votes_cast: int = 0
    loyalty: float = 0.8
    """Share of votes with leadership (rolling)."""


class Justice(Contract):
    id: str
    country: CountryId
    name: str
    seat: int
    appointed_by: str
    appointed_by_name: str
    confirmation_vote: tuple[int, int]
    confirmed_month: int
    judicial_philosophy: str
    ideology_vector: dict[str, float]
    age: int
    bio: str = ""
    opinion_ids: list[str] = Field(default_factory=list)
    active: bool = True


class LifeEvent(Contract):
    month: int
    text: str
    impact: float
    """-1 (very bad) .. +1 (very good)."""


class OpinionPoint(Contract):
    month: int
    approval: float
    """0-100."""
    top_issues: list[str]


class Household(Contract):
    """Single-row view of the statistical household table (see frame.HouseholdFrame)."""

    id: int
    income: float
    employment: Literal["employed", "unemployed", "out_of_labor_force"]
    sector: str
    age_profile: int
    health_status: float
    insured: bool
    region: int
    size: int
    wealth: float


class Citizen(Contract):
    id: str
    country: CountryId
    household_id: int
    name: str
    weight: float
    """Electorate share this persona represents (sums to 1 within a country)."""
    demographics: dict[str, str | int | float]
    """age, sex, race_ethnicity, education, occupation, region, urbanicity, household_size, income."""
    party_id: VoterLean
    faction: str = ""
    """Faction of their party the person is closest to; empty for independents."""
    ideology_vector: dict[str, float] = Field(default_factory=dict)
    issue_priorities: list[str]
    personality: str = ""
    life_feed: list[LifeEvent] = Field(default_factory=list)
    approval: float
    """0-100."""
    stance_on_bills: dict[str, float] = Field(default_factory=dict)
    opinion_history: list[OpinionPoint] = Field(default_factory=list)
    memory_summary: str = ""


class CitizenPost(Contract):
    id: str
    country: CountryId
    citizen_id: str
    citizen_name: str
    month: int
    channel: Literal["town_hall", "social_feed"]
    group_id: str
    text: str
    sentiment: float
    """-1..1"""
    topic: str = ""


class PollResult(Contract):
    """Persona poll. Informational: never feeds an outcome metric (D-006)."""

    country: CountryId
    month: int
    approval: float
    top_issues: list[tuple[str, float]]
    bill_support: dict[str, float] = Field(default_factory=dict)
    sample_size: int
