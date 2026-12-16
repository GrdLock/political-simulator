"""REST payloads. Routes are listed in docs/API.md."""

from typing import Literal

from pydantic import Field

from .common import Contract, CountryId, WorldMode
from .events import RunStatus, SimEvent
from .metrics import Faction, MetricDef, ScorePreset
from .policy import Parameter, PolicyLever
from .world import RunConfig, WorldState


class CountryInfo(Contract):
    id: CountryId
    name: str
    party_name: str
    color: str


class MetaPayload(Contract):
    countries: list[CountryInfo]
    metrics: list[MetricDef]
    metric_baselines: dict[str, float]
    levers: list[PolicyLever]
    factions: list[Faction]
    presets: list[ScorePreset]
    default_config: RunConfig


class SeriesPayload(Contract):
    """Monthly history; index i is months[i] (month 0 = baseline)."""

    months: list[int]
    series: dict[CountryId, dict[str, list[float]]]


class ParameterGroup(Contract):
    module: str
    parameters: list[Parameter]


class AttributionPoint(Contract):
    metric: str
    months: list[int]
    actual: list[float]
    without_law: list[float]
    effect_final: float


class AttributionPayload(Contract):
    law_id: str
    country: CountryId
    through_month: int
    points: list[AttributionPoint]


class RunSummary(Contract):
    run_id: str
    label: str
    created_at: str
    seed: int
    month: int
    total_months: int
    state: str
    open_mode: bool
    world_mode: WorldMode = "isolated"
    governance: str
    llm_profile: str
    overall: dict[CountryId, float] = Field(default_factory=dict)


class StatePayload(Contract):
    status: RunStatus
    world: WorldState | None


class ExportStatus(Contract):
    """Progress of building a run's self-contained HTML file."""
    state: Literal["none", "building", "ready", "error"] = "none"
    progress: float = 0.0
    detail: str = ""
    filename: str = ""


class EventsPage(Contract):
    events: list[SimEvent]
    next_after: int | None
