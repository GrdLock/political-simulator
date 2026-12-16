"""Fakes and builders for the agents tests: a SimContext with identical personas in every country, a scripted provider."""

import dataclasses
from collections.abc import Callable
from copy import deepcopy
from typing import Any

from test_core_support import make_static

from polsim.agents.gateway import Gateway
from polsim.agents.providers.base import ProviderRequest, ProviderResult
from polsim.config import StaticData
from polsim.contracts.common import COUNTRIES, CountryId
from polsim.contracts.events import LLMCallRecord, SimEvent
from polsim.contracts.interfaces import SimContext
from polsim.contracts.legislation import Bill
from polsim.contracts.people import Citizen, LifeEvent
from polsim.contracts.world import CountryState, RunConfig, WorldState

LEANS = ["R", "D", "L", "I"]


def static_with(**budget: Any) -> StaticData:
    s = make_static()
    models = deepcopy(s.models)
    for k, v in budget.items():
        if k in models["budget"]:
            models["budget"][k] = v
        else:
            models.setdefault(k, {}).update(v)
    return dataclasses.replace(s, models=models)


def persona(country: CountryId, i: int) -> Citizen:
    lean = LEANS[i % 4]
    events = []
    if i % 3 == 0:
        events.append(LifeEvent(month=1, text="Lost a job and started looking for work.", impact=-0.7))
    if i % 3 == 1:
        events.append(LifeEvent(month=1, text="Household income rose 12% to $61,000 a year.", impact=0.5))
    return Citizen(
        id=f"{country}-cit-{i:04d}", country=country, household_id=i, name=f"Person {i}", weight=1.0 / 24,
        demographics={"age": 25 + i, "sex": "female" if i % 2 else "male", "occupation": "nurse", "urbanicity": "suburban",
                      "region": "Midwest", "household_size": 3, "income": 50000 + 1000 * i},
        party_id=lean, ideology_vector={"market": 0.3 if lean in "RL" else -0.3, "tradition": 0.2},  # type: ignore[arg-type]
        issue_priorities=["jobs and wages", "taxes", "health care costs and coverage"][: 2 + i % 2], personality="Calm and practical.",
        life_feed=events, approval=50.0 + (i % 5), memory_summary=f"{25 + i}-year-old nurse in a suburban area.",
    )


def make_ctx(llm: Any, n: int = 24, month: int = 3, with_bill: bool = True) -> tuple[SimContext, list[tuple[str, dict[str, Any], str | None]]]:
    static = make_static()
    events: list[tuple[str, dict[str, Any], str | None]] = []
    countries = {}
    for c in COUNTRIES:
        bills = {}
        if with_bill:
            b = Bill(id=f"{c}-bill-0001", country=c, title="Test bill zero", sponsor_id="x", text="t", stage="floor_debate",
                     introduced_month=1, catalog_refs=["test-0"])
            bills[b.id] = b
        countries[c] = CountryState(
            id=c, name=f"Country {c}", label_party=c, levers=dict(static.baseline_levers), metrics=dict(static.baseline_metrics),
            citizens={p.id: p for p in (persona(c, i) for i in range(n))}, bills=bills,
        )
    cfg = RunConfig(seed=7, years=1, personas_per_country=n)
    world = WorldState(run_id="t", month=month, sim_date="2025-03-31", seed=7, run_config=cfg, countries=countries)

    def emit(type: Any, payload: dict[str, Any], country: CountryId | None = None) -> SimEvent:
        events.append((type, payload, country))
        return SimEvent(id=len(events), month=month, ts_sim="", ts_real="", country=country, type=type, payload={})

    ctx = SimContext(world=world, frames={}, llm=llm, emit=emit, static=static, config=cfg)
    return ctx, events


class FakeProvider:
    """replies: list of raw replies (str/dict/Exception, consumed in order, last repeats) or a callable(req) -> reply."""

    def __init__(self, replies: list[Any] | Callable[[ProviderRequest], Any], name: str = "ollama", cost: float | None = 0.0,
                 delay: float = 0.0):
        self.replies, self.name, self.cost, self.delay = replies, name, cost, delay
        self.calls: list[ProviderRequest] = []
        self.state = "ok"
        self.active = 0
        self.peak = 0

    async def call(self, req: ProviderRequest) -> ProviderResult:
        import asyncio

        self.calls.append(req)
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
        finally:
            self.active -= 1
        r = self.replies(req) if callable(self.replies) else self.replies[min(len(self.calls) - 1, len(self.replies) - 1)]
        if isinstance(r, Exception):
            raise r
        return ProviderResult(data=r, input_tokens=100, cached_input_tokens=10, output_tokens=20, cost_usd=self.cost)


def gateway(profile: str = "local", static: StaticData | None = None, providers: dict[str, Any] | None = None,
            records: list[LLMCallRecord] | None = None) -> Gateway:
    rec = records if records is not None else []
    return Gateway(static or make_static(), profile, on_call=rec.append, providers=providers)
