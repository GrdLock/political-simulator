from typing import Literal

from pydantic import Field

from .common import Contract, CountryId, LeverValue, PartyId, WorldMode
from .institutions import CourtCase, ElectionResult, Institutions, Precedent
from .legislation import Bill, ExecutiveOrder, Law, Vote
from .people import Citizen, CitizenPost, Justice, Politician, PollResult

LLMProfile = Literal["local", "plan", "api", "mock"]


class Shock(Contract):
    id: str
    type: Literal["recession", "pandemic", "natural_disaster", "financial_panic", "tech_boom", "scandal",
        "global_slump", "energy_price_spike", "foreign_conflict", "refugee_crisis",
        "war", "terrorism", "cyberattack", "civil_unrest"]
    """global_slump to refugee_crisis come from the outside world and exist only in connected mode. The last four are
    security events and need `RunConfig.security_events`."""
    name: str
    start_month: int
    duration_months: int
    severity: float
    """0-1; identical in every country."""
    effects: dict[str, float] = Field(default_factory=dict)
    """Channel -> peak intensity. Channels are listed in data/shock_channels.yaml."""
    target_role: str | None = None
    """Scandals: role slot hit (same slot in each country)."""
    description: str = ""


class RunConfig(Contract):
    seed: int = 42
    years: int = Field(default=20, ge=1, le=50)
    minutes_per_year: float = Field(default=7.5, ge=0)
    """0 = as fast as possible (headless)."""
    open_mode: bool = False
    security_events: bool = False
    """War, terrorism, cyberattacks and civil unrest. Off when absent, so runs saved before they existed are unchanged."""
    world_mode: WorldMode = "isolated"
    governance: Literal["agents", "scripted"] = "agents"
    llm_profile: LLMProfile = "local"
    sensitivity: Literal["none", "low", "high"] = "none"
    house_size: int = Field(default=61, ge=11, le=435)
    senate_size: int = Field(default=21, ge=6, le=100)
    personas_per_country: int = Field(default=150, ge=0, le=1000)
    households: int = Field(default=10_000, ge=500)
    start_year: int = 2025
    label: str = ""


class BilateralFlow(Contract):
    """Annualized flows from `source` to `target` this month. `W` is the outside world."""

    source: Literal["R", "D", "L", "W"]
    target: Literal["R", "D", "L", "W"]
    exports: float
    """Goods and services, billions of baseline dollars per year."""
    migrants: float
    """Thousands of people per year."""


class ExternalState(Contract):
    """Connected mode only: the outside world and the links between countries."""

    month: int
    world_demand_gap: float = 0.0
    """Percent deviation of outside-world demand from trend."""
    world_price_gap: float = 0.0
    """Percent deviation of world energy and goods prices from trend."""
    relations: dict[str, float] = Field(default_factory=dict)
    """Pair key such as 'D-R' or 'L-W' (ids sorted) -> -1 hostile .. +1 close."""
    flows: list[BilateralFlow] = Field(default_factory=list)
    latent: dict[str, float] = Field(default_factory=dict)


class ScoreSnapshot(Contract):
    month: int
    country: CountryId
    category_scores: dict[str, float]
    overall: float
    preset: str


class CountryState(Contract):
    id: CountryId
    name: str
    label_party: PartyId
    levers: dict[str, LeverValue]
    """Effective values this month, derived from baseline + laws (common.levers.effective_levers)."""
    metrics: dict[str, float]
    latent: dict[str, float] = Field(default_factory=dict)
    """Engine-internal stocks (capital, human capital, ...). Not shown in score views."""
    laws: dict[str, Law] = Field(default_factory=dict)
    bills: dict[str, Bill] = Field(default_factory=dict)
    votes: dict[str, Vote] = Field(default_factory=dict)
    executive_orders: dict[str, ExecutiveOrder] = Field(default_factory=dict)
    institutions: Institutions = Field(default_factory=Institutions)
    politicians: dict[str, Politician] = Field(default_factory=dict)
    justices: dict[str, Justice] = Field(default_factory=dict)
    cases: dict[str, CourtCase] = Field(default_factory=dict)
    precedents: list[Precedent] = Field(default_factory=list)
    citizens: dict[str, Citizen] = Field(default_factory=dict)
    posts: list[CitizenPost] = Field(default_factory=list)
    """Most recent ~200; full history is in the event log."""
    polls: list[PollResult] = Field(default_factory=list)
    elections: list[ElectionResult] = Field(default_factory=list)
    factions_balance: dict[str, int] = Field(default_factory=dict)
    """Faction id -> seats (House + Senate)."""
    scores: list[ScoreSnapshot] = Field(default_factory=list)
    """Balanced preset only. Other weightings are recomputed from metric history."""


class WorldState(Contract):
    run_id: str
    month: int
    """0 = start of sim (1 January of start_year). Month m has been simulated once month == m."""
    sim_date: str
    """ISO yyyy-mm-dd."""
    seed: int
    run_config: RunConfig
    countries: dict[CountryId, CountryState]
    shock_schedule: list[Shock] = Field(default_factory=list)
    external: ExternalState | None = None
    """None in isolated mode."""
    last_event_id: int = 0
