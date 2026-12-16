"""Fakes and helpers for the core tests (no real engine, population or LLM needed)."""

import asyncio
import dataclasses
from typing import Any

import numpy as np

from polsim.common.levers import effective_levers
from polsim.common.rng import rng_for
from polsim.config import StaticData, load_static
from polsim.contracts.common import COUNTRIES
from polsim.contracts.frame import HouseholdFrame
from polsim.contracts.interfaces import GovernanceSignals
from polsim.contracts.people import Citizen, LifeEvent
from polsim.contracts.policy import (
    CatalogLeverChange,
    PartySupport,
    PolicyCatalogEntry,
    SupportSource,
)
from polsim.contracts.world import RunConfig, Shock

LIFECYCLE = {"run.paused", "run.resumed", "llm.warning", "run.error"}


def make_frame(n: int = 20) -> HouseholdFrame:
    def z(dt: Any, v: float = 0) -> np.ndarray:
        return np.full(n, v, dtype=dt)

    return HouseholdFrame(
        market_income=z(np.float64, 50000), net_income=z(np.float64, 45000), wage_potential=z(np.float64, 50000),
        wealth=z(np.float64, 10000), health=z(np.float32, 0.7), employment=z(np.int8), sector=z(np.int8),
        age=z(np.int16, 40), education=z(np.int8, 1), insured=z(bool, True), region=z(np.int8), urban=z(np.int8, 1),
        size=z(np.int8, 2), lean=z(np.int8), crime_victim=z(bool),
    )


class FakePopulation:
    def sample_personas(self, frame: HouseholdFrame, country: str, seed: int, n: int) -> list[Citizen]:
        return [
            Citizen(
                id=f"{country}-cit-{i:04d}", country=country, household_id=i, name=f"P{i}", weight=1 / n,  # type: ignore[arg-type]
                demographics={"age": 40}, party_id="I", issue_priorities=["economy"], approval=50.0,
            )
            for i in range(n)
        ]

    def life_events(self, before: HouseholdFrame, after: HouseholdFrame, hid: int, month: int) -> list[LifeEvent]:
        if after.net_income[hid] < before.net_income[hid] - 1.0:
            return [LifeEvent(month=month, text="income fell", impact=-0.5)]
        return []


class FakeEngine:
    """Deterministic stand-in: metrics drift with noise from rng_for (country-free stream) and with lever values."""

    def __init__(self, static: StaticData):
        self.static = static
        self.step_calls: list[tuple[int, dict[str, float]]] = []
        self.cf_calls = 0

    def init_country(self, config: RunConfig):
        return self.static.baseline_metrics, {"stock": 1.0}, make_frame()

    def step(self, metrics, latent, frame, levers, shocks, month, seed, governance: GovernanceSignals):
        self.step_calls.append((month, dict(shocks)))
        noise = float(rng_for(seed, "fake.noise", month).normal())
        shift = sum(float(v) for v in levers.values() if isinstance(v, float)) * 1e-6
        out = {k: v * (1 + 0.001 * noise) + shift for k, v in metrics.items()}
        f = frame.copy()
        f.net_income = f.net_income + noise * 100.0 - shift
        return out, {"stock": latent["stock"] + 0.1}, f

    def counterfactual(self, config, laws, schedule, governance, through_month, exclude_law_id=None):
        self.cf_calls += 1
        use = [law for law in laws if law.id != exclude_law_id]
        metrics = self.static.baseline_metrics
        latent = {"stock": 1.0}
        frame = make_frame()
        series = {k: [v] for k, v in metrics.items()}
        for m in range(1, through_month + 1):
            levers = effective_levers(self.static.baseline_levers, use, m)
            metrics, latent, frame = self.step(metrics, latent, frame, levers, {}, m, config.seed, governance[m - 1])
            for k, v in metrics.items():
                series[k].append(v)
        return series


def fake_shock_intensity(schedule: list[Shock], month: int) -> dict[str, float]:
    return {"demand": 0.5} if any(s.start_month <= month < s.start_month + s.duration_months for s in schedule) else {}


def make_static(n_entries: int = 4) -> StaticData:
    """Real static data with a small catalog built from real levers."""
    static = load_static()
    cont = [x for x in static.levers.values() if x.type == "continuous"]
    entries = []
    for i, lev in enumerate(cont[:n_entries]):
        assert lev.min is not None and lev.max is not None
        span = lev.max - lev.min
        op = CatalogLeverChange(
            lever_id=lev.id, op="add" if i % 2 else "set",
            value=span * 0.2 if i % 2 else lev.min + span * 0.3, phase_in_years=1.0,
        )
        entries.append(
            PolicyCatalogEntry(
                id=f"test-{i}", name=f"Test {i}", description="test", domain=lev.domain, lever_changes=[op],
                party_support=PartySupport(R=0.3 + 0.1 * i, D=0.5, L=0.2 + 0.2 * (i % 2)), faction_support={},
                support_sources=[SupportSource(title="test")],
            )
        )
    return dataclasses.replace(static, catalog={e.id: e for e in entries})


def fake_config(years: int = 1, **kw: Any) -> RunConfig:
    base: dict[str, Any] = dict(
        seed=7, years=years, minutes_per_year=0, governance="scripted", llm_profile="mock", personas_per_country=5,
    )
    base.update(kw)
    return RunConfig(**base)


def fake_schedule() -> list[Shock]:
    return [
        Shock(id="s1", type="recession", name="Test recession", start_month=3, duration_months=4, severity=0.5,
              effects={"demand": 0.5})
    ]


def fake_deps(static: StaticData, **over: Any):
    from polsim.clock.simulation import SimDeps

    d = SimDeps(
        engine=FakeEngine(static), population=FakePopulation(), schedule=fake_schedule(),
        shock_intensity=fake_shock_intensity,
    )
    for k, v in over.items():
        setattr(d, k, v)
    return d


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    async def sleep(self, seconds: float, wake: asyncio.Event) -> None:
        self.sleeps.append(round(seconds, 6))
        self.t += seconds
        await asyncio.sleep(0)


class ScriptGov:
    """Wraps scripted governance with hooks: per-month callback (may raise HoldRun or advance a fake clock)."""

    def __init__(self, on_month=None):
        from polsim.governance.scripted import ScriptedGovernance

        self.inner = ScriptedGovernance()
        self.on_month = on_month

    async def setup(self, ctx, country):
        await self.inner.setup(ctx, country)

    async def run_month(self, ctx, country):
        if self.on_month is not None and country == COUNTRIES[0]:
            await self.on_month(ctx)
        await self.inner.run_month(ctx, country)


def comparable_events(events) -> list[tuple]:
    """Events minus lifecycle noise and ids/ts_real, for equality across pause/resume/restart."""
    return [
        (e.month, e.ts_sim, e.country, e.type, e.payload) for e in events if e.type not in LIFECYCLE
    ]
