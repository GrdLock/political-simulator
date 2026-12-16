"""Fakes and helpers for the elections and judiciary tests (no real LLM, and no dependence on agents or legislature)."""

import zlib
from collections.abc import Callable
from typing import Any

from polsim.clock.calendar import month_of_year, sim_date
from polsim.config import StaticData, load_static
from polsim.contracts.common import COUNTRIES, CountryId
from polsim.contracts.events import SimEvent
from polsim.contracts.interfaces import SimContext
from polsim.contracts.legislation import FactionTally, Law, LeverChange, Vote
from polsim.contracts.people import Justice, Politician
from polsim.contracts.world import CountryState, RunConfig, WorldState
from polsim.elections import deps as election_deps
from polsim.elections.founding import seat_government
from polsim.elections.run import run_elections
from polsim.elections.terms import begin_terms
from polsim.judiciary import court
from polsim.judiciary import deps as court_deps
from polsim.population.model import Population
from polsim.population.personas import sample_personas

_FRAME: dict[int, Any] = {}


class FakeLLM:
    """complete() returns fallback(); optionally a custom responder per purpose."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.responders: dict[str, Callable[[Any], Any]] = {}

    async def complete(self, purpose, *, country, month, system, prompt, schema, fallback, validate=None):  # noqa: ANN001
        self.calls.append(purpose)
        if purpose in self.responders:
            return self.responders[purpose](fallback())
        return fallback()

    def status(self) -> Any:
        return None


class Harness:
    def __init__(self, *, open_mode: bool = False, seed: int = 42, personas: int = 24, house: int = 61, senate: int = 21,
                 static: StaticData | None = None):
        self.static = static or load_static()
        cfg = RunConfig(seed=seed, years=20, open_mode=open_mode, house_size=house, senate_size=senate,
                        personas_per_country=personas, llm_profile="mock", minutes_per_year=0, households=500)
        if seed not in _FRAME:
            _FRAME[seed] = Population(self.static).generate(seed, 500)
        self.frames = {c: _FRAME[seed] for c in COUNTRIES}
        countries = {}
        for c in COUNTRIES:
            cs = CountryState(
                id=c, name=f"Country {c}", label_party=c, levers=dict(self.static.baseline_levers),
                metrics=dict(self.static.baseline_metrics),
            )
            for cit in sample_personas(self.frames[c], c, seed, personas):
                cs.citizens[cit.id] = cit
            countries[c] = cs
        self.world = WorldState(run_id="t", month=0, sim_date=sim_date(2025, 0), seed=seed, run_config=cfg, countries=countries)
        self.events: list[SimEvent] = []
        self.llm = FakeLLM()
        self.ctx = self.make_ctx(self.world)
        self.reject_next = 0

    def make_ctx(self, world: WorldState) -> SimContext:
        def emit(type, payload, country=None):  # noqa: ANN001
            world.last_event_id += 1
            ev = SimEvent(id=world.last_event_id, month=world.month, ts_sim=world.sim_date, ts_real="", country=country,
                          type=type, payload=payload)
            self.events.append(ev)
            return ev

        return SimContext(world=world, frames=self.frames, llm=self.llm, emit=emit, static=self.static, config=world.run_config)  # type: ignore[arg-type]

    def set_month(self, m: int) -> None:
        self.world.month = m
        self.world.sim_date = sim_date(self.world.run_config.start_year, m)

    def of(self, type: str, country: str | None = None) -> list[SimEvent]:
        return [e for e in self.events if e.type == type and (country is None or e.country == country)]

    async def setup(self) -> None:
        for c in COUNTRIES:
            await seat_government(self.ctx, c)

    def add_law(self, c: CountryId, tags: list[str], *, n_changes: int = 2, source: str = "bill", title: str | None = None) -> Law:
        cs = self.world.countries[c]
        levers = [lv for lv in self.static.levers.values() if lv.type == "continuous"][:8]
        changes = []
        for i in range(n_changes):
            lv = levers[(len(cs.laws) + i) % len(levers)]
            assert lv.min is not None and lv.max is not None
            changes.append(LeverChange(lever_id=lv.id, from_value=float(lv.baseline_value), to_value=lv.min + 0.7 * (lv.max - lv.min)))  # type: ignore[arg-type]
        law = Law(
            id=f"{c}-law-{len(cs.laws) + 1:04d}", country=c, bill_id=None if source == "executive_order" else f"{c}-bill-{len(cs.laws) + 1:04d}",
            source=source, title=title or f"Test Law {len(cs.laws) + 1}", enacted_month=self.world.month,  # type: ignore[arg-type]
            effective_month=self.world.month + 3, lever_changes=changes, constitutional_tags=tags,
        )
        cs.laws[law.id] = law
        return law


def fake_cast_ballots_factory(h: Harness, log: list[list[Any]] | None = None):  # noqa: ANN201
    async def cast(ctx: SimContext, c: CountryId, contests: list[Any]) -> dict[str, dict[str, str]]:
        if log is not None:
            log.append(contests)
        out: dict[str, dict[str, str]] = {}
        for ct in contests:
            keys = sorted(ct.candidates)
            out[ct.id] = {cid: keys[zlib.crc32(f"{cid}{ct.id}".encode()) % len(keys)] for cid in ctx.country(c).citizens}
        return out

    return cast


def fake_hold_vote_factory(h: Harness):  # noqa: ANN201
    async def hold_vote(ctx: SimContext, c: CountryId, *, chamber, stage, subject, prescore, threshold, context, bill=None, members=None):  # noqa: ANN001, ANN202
        cs = ctx.country(c)
        ids = members or sorted(p.id for p in cs.politicians.values() if p.role == ("senator" if chamber == "senate" else "representative"))
        votes: dict[str, Any] = {}
        for pid in ids:
            yea = prescore(cs.politicians[pid]) >= 0.5
            votes[pid] = "yea" if yea else "nay"
        yeas = sum(1 for v in votes.values() if v == "yea")
        nays = len(votes) - yeas
        if h.reject_next > 0:
            h.reject_next -= 1
            yeas, nays = nays, yeas
            votes = {k: ("nay" if v == "yea" else "yea") for k, v in votes.items()}
        v = Vote(
            id=f"{c}-vote-{len(cs.votes) + 1:04d}", country=c, chamber=chamber, stage=stage, subject=subject, month=ctx.month,
            member_votes=votes, tally=[FactionTally(faction="all", yea=yeas, nay=nays)], yeas=yeas, nays=nays,
            threshold=threshold, result="passed" if yeas / max(yeas + nays, 1) > threshold else "failed",
        )
        cs.votes[v.id] = v
        ctx.emit("vote.held", {"vote": v}, c)
        return v

    return hold_vote


def install(h: Harness, monkeypatch: Any, ballots_log: list[list[Any]] | None = None) -> None:
    monkeypatch.setattr(election_deps, "cast_ballots", fake_cast_ballots_factory(h, ballots_log))
    monkeypatch.setattr(court_deps, "hold_vote", fake_hold_vote_factory(h))


async def run_months(h: Harness, months: int, *, start: int = 1, laws_every: int = 0, courts: bool = True,
                     countries: tuple[CountryId, ...] = COUNTRIES) -> None:
    """Calendar driver in the documented order: begin_terms (Jan), court, [laws], elections (monthly call, acts in Nov)."""
    tags = ["first_amendment", "commerce_clause", "taxing_power", "due_process", "second_amendment", "spending_power"]
    n = 0
    for m in range(start, months + 1):
        h.set_month(m)
        for c in countries:
            await begin_terms(h.ctx, c)
            if courts:
                await court.run_month(h.ctx, c)
            if laws_every and m % laws_every == 0:
                n += 1
                h.add_law(c, [tags[(n + m) % len(tags)]] if n % 5 else [], source="executive_order" if n % 5 == 0 else "bill")
            await run_elections(h.ctx, c)


def seated(cs: CountryState, role: str) -> list[Politician]:
    return sorted((p for p in cs.politicians.values() if p.role == role), key=lambda p: p.id)


def justices_active(cs: CountryState) -> list[Justice]:
    return [j for j in cs.justices.values() if j.active]


__all__ = ["Harness", "install", "run_months", "month_of_year"]
