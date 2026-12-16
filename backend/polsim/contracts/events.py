"""Append-only event log. Events carry FULL updated entities, so the UI reducer that applies live events also
drives replay. Payload keys per type are fixed in EVENT_PAYLOADS."""

from typing import Any, Literal

from pydantic import Field

from .common import Contract, CountryId, WorldMode
from .world import LLMProfile

EventType = Literal[
    "run.started", "run.paused", "run.resumed", "run.finished", "run.error",
    "clock.month", "metrics.monthly", "score.snapshot", "levers.changed",
    "shock.started", "shock.ended",
    "bill.updated", "vote.held", "law.updated", "executive_order.issued",
    "budget.passed", "shutdown.started", "shutdown.ended",
    "institutions.updated", "politicians.updated",
    "justice.nominated", "justice.confirmed", "justice.rejected", "justice.vacated",
    "case.updated", "precedent.added",
    "election.held", "citizens.updated", "citizen.post", "poll.result",
    "headline", "llm.warning", "external.updated",
]

EVENT_PAYLOADS: dict[str, str] = {
    "run.started": "{config: RunConfig}",
    "run.paused": "{}", "run.resumed": "{}", "run.finished": "{}", "run.error": "{message}",
    "clock.month": "{month, sim_date}",
    "metrics.monthly": "{month, metrics: {metric_id: value}}",
    "score.snapshot": "{score: ScoreSnapshot}",
    "levers.changed": "{levers: {lever_id: value}} (changed levers only)",
    "shock.started": "{shock: Shock} (country = null)", "shock.ended": "{shock: Shock} (country = null)",
    "bill.updated": "{bill: Bill}", "vote.held": "{vote: Vote}",
    "law.updated": "{law: Law, change: enacted|struck|partially_struck|repealed}",
    "executive_order.issued": "{order: ExecutiveOrder, law: Law}",
    "budget.passed": "{bill_id, sim_year}", "shutdown.started": "{reason}", "shutdown.ended": "{}",
    "institutions.updated": "{institutions: Institutions, factions_balance: {faction: seats}}",
    "politicians.updated": "{politicians: {id: Politician}} (changed only)",
    "justice.nominated": "{justice: Justice}", "justice.confirmed": "{justice: Justice}",
    "justice.rejected": "{justice: Justice}", "justice.vacated": "{justice: Justice, reason}",
    "case.updated": "{case: CourtCase}", "precedent.added": "{precedent: Precedent}",
    "election.held": "{election: ElectionResult}",
    "citizens.updated": "{citizens: {id: Citizen}} (changed only)",
    "citizen.post": "{post: CitizenPost}", "poll.result": "{poll: PollResult}",
    "headline": "{text, kind, ref_id?}", "llm.warning": "{message, provider}",
    "external.updated": "{external: ExternalState} (connected mode, quarterly, country = null)",
}


class SimEvent(Contract):
    id: int
    month: int
    ts_sim: str
    ts_real: str
    country: CountryId | None = None
    type: EventType
    payload: dict[str, Any] = Field(default_factory=dict)


class ModelUsage(Contract):
    model: str
    provider: str
    calls: int = 0
    failures: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    usd_equivalent: float = 0.0
    """API list-price equivalent. Plan usage is not billed per call; Ollama is always 0."""


class LLMStatus(Contract):
    profile: LLMProfile
    claude_cli: Literal["ok", "missing", "not_signed_in", "limit_reached", "unused", "unknown"] = "unknown"
    anthropic_api: Literal["ok", "missing_key", "error", "unused", "unknown"] = "unknown"
    ollama: Literal["ok", "unreachable", "model_missing", "unused", "unknown"] = "unknown"
    usage: list[ModelUsage] = Field(default_factory=list)
    usd_equivalent_total: float = 0.0
    warn_at: float = 0.0
    hard_cap: float = 0.0
    in_flight: int = 0
    queued: int = 0
    warnings: list[str] = Field(default_factory=list)


RunState = Literal["idle", "running", "paused", "holding", "finished", "error"]


class RunStatus(Contract):
    run_id: str | None = None
    state: RunState = "idle"
    """holding = stopped itself (budget cap or plan limit) and needs the user."""
    hold_reason: str = ""
    month: int = 0
    sim_date: str = ""
    total_months: int = 240
    minutes_per_year: float = 7.5
    month_progress: float = 0.0
    waiting_on: list[str] = Field(default_factory=list)
    behind_seconds: float = 0.0
    seed: int = 42
    open_mode: bool = False
    world_mode: WorldMode = "isolated"
    llm: LLMStatus | None = None


class StateDelta(Contract):
    """Throttled (<= 4/s) websocket heartbeat."""

    status: RunStatus


class WsMessage(Contract):
    """Every websocket frame. `kind` says which optional field is set (hello carries delta)."""

    kind: Literal["hello", "events", "delta"]
    events: list[SimEvent] | None = None
    delta: StateDelta | None = None


class LLMCallRecord(Contract):
    id: int | None = None
    ts_real: str
    month: int
    country: CountryId | None
    purpose: str
    provider: str
    model: str
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    usd_equivalent: float = 0.0
    ok: bool = True
    attempts: int = 1
    used_fallback: bool = False
    error: str = ""
