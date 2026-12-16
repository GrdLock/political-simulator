"""Seams between packages. Implementations live in the package named in each docstring.

Determinism rule: never use `random`, `np.random` globals or wall-clock time in simulation logic. Get a generator
from `common.rng.rng_for(seed, stream, month)`. Streams for world noise must NOT contain the country id, so all
three countries draw identical noise. Streams for who-does-what politics may include it.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol, TypeVar

import numpy as np
from pydantic import BaseModel

from .common import CountryId, LeverValue
from .events import EventType, LLMStatus, SimEvent
from .frame import HouseholdFrame
from .legislation import Law
from .people import Citizen, LifeEvent
from .world import CountryState, ExternalState, RunConfig, Shock, WorldState

if TYPE_CHECKING:
    from ..config import StaticData

T = TypeVar("T", bound=BaseModel)

Purpose = Literal[
    "citizen_chatter", "citizen_vote", "poll_response", "legislator_vote", "committee_amendment",
    "leader_strategy", "president", "bill_drafting", "bill_compiler", "justice_opinion", "persona_generation",
]


# ---------------------------------------------------------------- engine
class ParamLookup(Protocol):
    """common.params.ParamSet: p["macro.alpha"] -> float (already swapped for sensitivity mode)."""

    def __getitem__(self, key: str) -> float: ...


@dataclass
class GovernanceSignals:
    """Factual political events the engine may react to (trust/approval only). No LLM opinion goes in here."""

    shutdown_active: bool = False
    laws_enacted_12m: int = 0
    bills_died_12m: int = 0


@dataclass
class ModuleContext:
    """Input to one engine module for one month. Modules must not mutate it."""

    month: int
    seed: int
    prev: dict[str, float]
    """Metrics at end of last month, overlaid with values written by modules earlier in this month's pipeline."""
    baseline: dict[str, float]
    latent: dict[str, float]
    levers: dict[str, LeverValue]
    shocks: dict[str, float]
    """Channel -> current intensity summed over active shocks (absent when none)."""
    params: ParamLookup
    governance: GovernanceSignals

    def num(self, lever_id: str) -> float:
        """Numeric lever value; booleans become 0/1. Raises for categorical levers."""
        v = self.levers[lever_id]
        if isinstance(v, str):
            raise TypeError(f"{lever_id} is categorical")
        return float(v)

    def cat(self, lever_id: str) -> str:
        return str(self.levers[lever_id])

    def shock(self, channel: str) -> float:
        return self.shocks.get(channel, 0.0)

    def rng(self, stream: str) -> np.random.Generator:
        from ..common.rng import rng_for

        return rng_for(self.seed, stream, self.month)


@dataclass
class ModuleResult:
    metrics: dict[str, float] = field(default_factory=dict)
    latent: dict[str, float] = field(default_factory=dict)


@dataclass
class PopulationSignals:
    """What the population micro-simulation needs from the macro side each month."""

    month: int
    seed: int
    levers: dict[str, LeverValue]
    metrics: dict[str, float]
    """Current metrics (unemployment, participation, real_wage_index, coverage_rate, crime, ...)."""


@dataclass
class DistributionStats:
    gini: float
    poverty_rate: float
    median_income: float
    mean_net_income: float
    top_decile_share: float


class PopulationModel(Protocol):
    """population.model.Population"""

    def generate(self, seed: int, n: int) -> HouseholdFrame:
        """Identical output for every country."""
        ...

    def step(
        self, frame: HouseholdFrame, signals: PopulationSignals, params: ParamLookup
    ) -> tuple[HouseholdFrame, DistributionStats]:
        """Pure: returns a new frame."""
        ...

    def sample_personas(self, frame: HouseholdFrame, country: CountryId, seed: int, n: int) -> list[Citizen]:
        """Same households, names and traits for each country; only id/country differ."""
        ...

    def life_events(
        self, before: HouseholdFrame, after: HouseholdFrame, household_id: int, month: int
    ) -> list[LifeEvent]: ...


class OutcomeEngine(Protocol):
    """engine.pipeline.Engine(static, population, sensitivity). Pure and deterministic."""

    def init_country(self, config: RunConfig) -> tuple[dict[str, float], dict[str, float], HouseholdFrame]:
        """-> (metrics, latent, frame) at month 0. Same for every country."""
        ...

    def step(
        self, metrics: dict[str, float], latent: dict[str, float], frame: HouseholdFrame,
        levers: dict[str, LeverValue], shocks: dict[str, float], month: int, seed: int,
        governance: GovernanceSignals,
    ) -> tuple[dict[str, float], dict[str, float], HouseholdFrame]: ...

    def counterfactual(
        self, config: RunConfig, laws: list[Law], schedule: list[Shock], governance: list[GovernanceSignals],
        through_month: int, exclude_law_id: str | None = None,
    ) -> dict[str, list[float]]:
        """Replay months 1..through_month; returns metric -> monthly series (index 0 = baseline).
        governance[i] applies to month i+1."""
        ...


@dataclass
class CountryEconomy:
    """One country's inputs to the external module."""

    metrics: dict[str, float]
    latent: dict[str, float]
    levers: dict[str, LeverValue]


class ExternalModel(Protocol):
    """engine.external.ExternalModel(static, params). Connected mode only. Pure and deterministic.

    It couples the countries BEFORE they step: results reach each country's engine only as extra intensities on the
    existing shock channels plus the `ext_*` channels in data/shock_channels.yaml, so the engine itself stays unaware of
    other countries and isolated mode is bit-identical to a build without this module.
    """

    def init(self, config: RunConfig) -> ExternalState: ...

    def step(
        self, state: ExternalState, economies: dict[CountryId, CountryEconomy], schedule: list[Shock], month: int, seed: int
    ) -> tuple[ExternalState, dict[CountryId, dict[str, float]], dict[CountryId, dict[str, float]]]:
        """-> (new state, channel intensities per country, connected_only metrics per country)."""
        ...


# ---------------------------------------------------------------- LLM gateway
class LLMGateway(Protocol):
    """agents.gateway.Gateway"""

    async def complete(
        self, purpose: Purpose, *, country: CountryId | None, month: int, system: str, prompt: str,
        schema: type[T], fallback: Callable[[], T], validate: Callable[[T], list[str]] | None = None,
    ) -> T:
        """Return a validated `schema` instance.

        system: stable, cacheable text (role, rules, persona block). prompt: the volatile part.
        validate: optional semantic check; returned error strings are fed back for repair (max 2 retries).
        fallback: deterministic heuristic producing a legal answer. Used after failed retries and for every call in
        the `mock` profile, so it must be good enough to run the whole simulation.
        Raises HoldRun when a budget cap or plan usage limit is hit; callers must let it propagate.
        """
        ...

    def status(self) -> LLMStatus: ...


class HoldRun(Exception):
    """Stop the clock, keep state intact, and ask the user. Never silently degrade."""


# ---------------------------------------------------------------- simulation context
class EmitFn(Protocol):
    def __call__(self, type: EventType, payload: dict[str, Any], country: CountryId | None = None) -> SimEvent: ...


@dataclass
class SimContext:
    """Passed to every political subsystem. Subsystems mutate `world.countries[c]` and emit an event for each change."""

    world: WorldState
    frames: dict[CountryId, HouseholdFrame]
    llm: LLMGateway
    emit: EmitFn
    static: "StaticData"
    config: RunConfig

    @property
    def month(self) -> int:
        """The month being simulated (1-based; 1 = January of year 1)."""
        return self.world.month

    def country(self, c: CountryId) -> CountryState:
        return self.world.countries[c]

    def rng(self, stream: str) -> np.random.Generator:
        from ..common.rng import rng_for

        return rng_for(self.world.seed, stream, self.world.month)

    def new_id(self, c: CountryId, prefix: str, existing: Any) -> str:
        """Deterministic id, e.g. 'R-bill-0012'. `existing` is the container holding current ids (dict keyed by id, or
        a list of objects with .id). Highest number in use + 1, never the count: old items get pruned, and a count would
        hand out an id that is still in use."""
        ids = existing if isinstance(existing, dict) else [getattr(x, "id", "") for x in existing]
        top = max((int(i.rsplit("-", 1)[-1]) for i in ids if i.rsplit("-", 1)[-1].isdigit()), default=0)
        return f"{c}-{prefix}-{top + 1:04d}"


class Governance(Protocol):
    """Runs one country's politics for one month, BEFORE the engine steps. Implementations:
    governance.scripted.ScriptedGovernance (random catalog bills, no LLM) and governance.agents.AgentGovernance."""

    async def setup(self, ctx: SimContext, country: CountryId) -> None:
        """Month 0: seat the founding government."""
        ...

    async def run_month(self, ctx: SimContext, country: CountryId) -> None: ...
