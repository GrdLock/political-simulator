"""Fakes and builders for the legislature and executive tests: a FakeLLM, a seeded government, a month driver."""

import dataclasses
from collections.abc import Callable
from typing import Any

import numpy as np

from polsim.common.levers import effective_levers
from polsim.common.rng import rng_for
from polsim.config import StaticData, load_static
from polsim.contracts.common import COUNTRIES, CountryId
from polsim.contracts.events import LLMStatus, SimEvent
from polsim.contracts.interfaces import SimContext
from polsim.contracts.people import DistrictProfile, Politician
from polsim.contracts.world import CountryState, RunConfig, WorldState
from polsim.executive import president
from polsim.legislature import congress
from polsim.legislature.organize import organize_congress
from polsim.population.names import make_name

INTERESTS = ["labor unions", "small business", "health industry", "teachers", "energy producers", "gun owners"]


class FakeLLM:
    """Gateway stand-in. `complete` returns `fallback()` unless an override for the purpose is set.

    Overrides get (prompt, schema, fallback) and return a model; like the real gateway, an answer that fails `validate`
    is retried twice and then replaced by the fallback."""

    def __init__(self, overrides: dict[str, Callable[..., Any]] | None = None):
        self.overrides = overrides or {}
        self.calls: list[tuple[str, str]] = []

    async def complete(
        self, purpose, *, country, month, system, prompt, schema, fallback, validate=None  # noqa: ANN001
    ):
        self.calls.append((purpose, prompt))
        fn = self.overrides.get(purpose)
        if fn is None:
            return fallback()
        for _ in range(3):
            out = fn(prompt, schema, fallback)
            if validate is None or not validate(out):
                return out
        return fallback()

    def status(self) -> LLMStatus:
        return LLMStatus(profile="mock")

    def count(self, purpose: str) -> int:
        return sum(1 for p, _ in self.calls if p == purpose)


def seed_government(static: StaticData, world: WorldState, c: CountryId, house: int = 61, senate: int = 21) -> None:
    cs = world.countries[c]
    facs = sorted((f for f in static.factions.values() if f.party == c), key=lambda f: f.id)
    rng = rng_for(world.seed, f"test.gov.{c}", 0)

    def alloc(n: int) -> list[str]:
        raw = [f.initial_share * n for f in facs]
        counts = [int(x) for x in raw]
        order = sorted(range(len(facs)), key=lambda i: -(raw[i] - counts[i]))
        for i in order[: n - sum(counts)]:
            counts[i] += 1
        return [f.id for f, k in zip(facs, counts, strict=True) for _ in range(k)]

    serial = 0

    def make(role: str, faction: str) -> Politician:
        nonlocal serial
        serial += 1
        f = static.factions[faction]
        vec = {a: float(np.clip(v + rng.normal(0, 0.12), -1, 1)) for a, v in f.ideology.items()}
        lean = {"R": 0.35, "D": 0.35, "L": 0.12, "I": 0.18}
        return Politician(
            id=f"{c}-pol-{serial:04d}", country=c, name=make_name(rng), role=role, party=c, faction=faction,  # type: ignore[arg-type]
            district_profile=DistrictProfile(
                name=f"District {serial}", region=int(rng.integers(0, 4)), urban_share=float(rng.random()),
                median_income=50000.0, senior_share=0.2, lean=lean,
            ),
            ideology_vector=vec, ambition=float(rng.random()), approval=float(rng.uniform(40, 70)),
            age=int(rng.integers(35, 70)), interests=[INTERESTS[int(rng.integers(0, len(INTERESTS)))]],
            terms_served=int(rng.integers(0, 5)),
        )

    for fid in alloc(house):
        p = make("representative", fid)
        cs.politicians[p.id] = p
    for fid in alloc(senate):
        p = make("senator", fid)
        cs.politicians[p.id] = p
    pres = make("president", max(facs, key=lambda f: f.initial_share).id)
    cs.politicians[pres.id] = pres
    cs.institutions.president_id = pres.id
    cs.factions_balance = {f.id: sum(1 for p in cs.politicians.values() if p.faction == f.id) for f in facs}


def make_world(static: StaticData, seed: int = 11) -> WorldState:
    countries = {
        c: CountryState(
            id=c, name=f"Country {c}", label_party=c, levers=dict(static.baseline_levers),
            metrics=dict(static.baseline_metrics),
        )
        for c in COUNTRIES
    }
    w = WorldState(
        run_id="t", month=1, sim_date="2025-01-01", seed=seed, run_config=RunConfig(seed=seed), countries=countries,
    )
    for c in COUNTRIES:
        seed_government(static, w, c)
    return w


def make_ctx(
    static: StaticData | None = None, seed: int = 11, llm: FakeLLM | None = None
) -> tuple[SimContext, list[SimEvent]]:
    static = static or load_static()
    world = make_world(static, seed)
    events: list[SimEvent] = []

    def emit(type, payload, country=None):  # noqa: ANN001, ANN202
        ev = SimEvent(
            id=len(events) + 1, month=world.month, ts_sim="x", ts_real="x", country=country, type=type, payload=payload
        )
        events.append(ev)
        return ev

    ctx = SimContext(
        world=world, frames={}, llm=llm or FakeLLM(), emit=emit, static=static, config=world.run_config,  # type: ignore[arg-type]
    )
    return ctx, events


async def organize_all(ctx: SimContext) -> None:
    for c in COUNTRIES:
        await organize_congress(ctx, c)


def set_month(ctx: SimContext, month: int) -> None:
    ctx.world.month = month
    for c in COUNTRIES:
        cs = ctx.country(c)
        cs.levers = effective_levers(ctx.static.baseline_levers, cs.laws.values(), month)


async def run_months(
    ctx: SimContext, first: int, last: int, countries: tuple[CountryId, ...] = COUNTRIES, executive: bool = True
) -> None:
    for m in range(first, last + 1):
        set_month(ctx, m)
        for c in countries:
            await congress.run_month(ctx, c)
            if executive:
                await president.run_month(ctx, c)


def with_catalog(static: StaticData, entries: list) -> StaticData:
    return dataclasses.replace(static, catalog={**static.catalog, **{e.id: e for e in entries}})


def sim_override(static: StaticData, **legislature: Any) -> StaticData:
    sim = {**static.sim, "legislature": {**static.sim["legislature"], **legislature}}
    return dataclasses.replace(static, sim=sim)
