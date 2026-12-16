"""The simulation clock: owns one run's world, event log, persistence and pacing.

Month loop (see `_step_month`): shocks -> governance (3 countries concurrently) -> effective levers -> engine (3
threads) -> metrics -> scores -> persona life feeds -> trim -> clock. Events are collected per month and published
only when the month commits, so a month that is rolled back (HoldRun, error) never reaches a client and ids are never
reused after having been seen. Pause, hold and error all stop at a month boundary with state restored to the last
committed month.
"""

import asyncio
import json
import logging
import secrets
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from pydantic_core import to_json

from .. import config as cfg
from ..common.levers import effective_levers
from ..config import StaticData, load_static
from ..contracts.common import COUNTRIES, CountryId
from ..contracts.events import EventType, LLMCallRecord, LLMStatus, RunState, RunStatus, SimEvent
from ..contracts.frame import LEANS, HouseholdFrame
from ..contracts.interfaces import GovernanceSignals, HoldRun, SimContext
from ..contracts.legislation import Bill
from ..contracts.world import CountryState, RunConfig, Shock, WorldState
from ..elections.electorate import national_mood
from ..population import parties
from ..population.model import arrival_rows
from ..population.personas import switch_persona
from ..state.store import DB_NAME, Batch, RunStore, SnapshotData, run_dir
from . import activity
from .calendar import month_of_year, sim_date
from .pacing import Pacer, RealClock
from .scores import snapshot as score_snapshot

log = logging.getLogger("polsim.clock")
ACTIVE_STATES: tuple[RunState, ...] = ("running",)


@dataclass
class SimDeps:
    """Optional overrides (tests, alternative implementations). None = build the real component lazily."""

    engine: Any = None
    population: Any = None
    governance: Any = None
    gateway: Any = None
    schedule: list[Shock] | None = None
    shock_intensity: Callable[[list[Shock], int], dict[str, float]] | None = None
    clock: Any = None
    external: Any = None


class NullGateway:
    """Stands in for the LLM gateway when governance is scripted."""

    def __init__(self, profile: str):
        self.profile = profile

    async def complete(self, *a: Any, **k: Any) -> Any:
        raise RuntimeError("no LLM gateway in scripted mode")

    def status(self) -> LLMStatus:
        return LLMStatus(profile=self.profile)  # type: ignore[arg-type]


def new_run_id(seed: int) -> str:
    return f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-s{seed}-{secrets.token_hex(2)}"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _last_month(b: Bill) -> int:
    return b.history[-1].month if b.history else b.introduced_month


def signals_for(cs: CountryState, month: int) -> GovernanceSignals:
    return GovernanceSignals(
        shutdown_active=cs.institutions.shutdown_active,
        laws_enacted_12m=sum(1 for law in cs.laws.values() if law.enacted_month > month - 12),
        bills_died_12m=sum(1 for b in cs.bills.values() if b.stage == "died" and _last_month(b) > month - 12),
    )


def make_population(static: StaticData) -> Any:
    from ..population.model import Population

    return Population(static)


def make_engine(static: StaticData, population: Any, sensitivity: str) -> Any:
    from ..engine.pipeline import Engine

    return Engine(static, population, sensitivity)


def make_external(static: StaticData, sensitivity: str) -> Any:
    from ..common.params import ParamSet
    from ..engine.external import ExternalModel

    return ExternalModel(static, ParamSet(static.parameters.values(), sensitivity))  # type: ignore[arg-type]


class Simulation:
    def __init__(
        self, store: RunStore, world: WorldState, frames: dict[CountryId, HouseholdFrame],
        signals: dict[CountryId, list[GovernanceSignals]], static: StaticData, deps: SimDeps, world_json: str,
    ):
        self.store, self.world, self.frames, self.signals = store, world, frames, signals
        self.static, self.deps = static, deps
        self.committed_json = world_json
        self.committed_month, self.committed_date = world.month, world.sim_date
        self.state: RunState = "paused"
        self.hold_reason = ""
        self.clock = deps.clock or RealClock()
        self.pacer = Pacer()
        self.population = deps.population or make_population(static)
        self.engine = deps.engine or make_engine(static, self.population, world.run_config.sensitivity)
        self.external: Any = None
        if world.run_config.world_mode == "connected":
            self.external = deps.external or make_external(static, world.run_config.sensitivity)
        if deps.shock_intensity is not None:
            self._shock_intensity = deps.shock_intensity
        else:
            from ..engine.pipeline import shock_intensity

            self._shock_intensity = shock_intensity
        if deps.governance is not None:
            self.governance = deps.governance
        else:
            from ..governance import make_governance

            self.governance = make_governance(world.run_config.governance)
        self.gateway = self._build_gateway(world.run_config.llm_profile)
        self.listeners: list[Callable[[list[SimEvent]], None]] = []
        self._pending_events: list[SimEvent] = []
        self._pending_metrics: list[tuple[int, str, dict[str, float]]] = []
        self._pending_llm: list[LLMCallRecord] = []
        self._pause_requested = False
        self._save_requested = False
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._month_t0: float | None = None
        self._stage = 0.0
        self._sig_len = 0
        self._finishing = False
        self._start_frames: dict[CountryId, HouseholdFrame] | None = None

    # ------------------------------------------------------------ construction
    @property
    def run_id(self) -> str:
        return self.world.run_id

    @property
    def total_months(self) -> int:
        return self.world.run_config.years * 12

    def _build_gateway(self, profile: str) -> Any:
        if self.deps.gateway is not None:
            return self.deps.gateway
        if self.world.run_config.governance == "scripted":
            return NullGateway(profile)
        from ..agents.gateway import Gateway

        gw = Gateway(self.static, profile, on_call=self._on_llm_call)  # type: ignore[call-arg]
        # Loading a run or switching profile must not reset its usage, or the spending cap would start over.
        gw.seed_totals(LLMCallRecord(**r) for r in self.store.llm_calls())
        return gw

    def _on_llm_call(self, record: LLMCallRecord) -> None:
        self._pending_llm.append(record)

    @classmethod
    async def create(
        cls, config: RunConfig, *, run_id: str | None = None, runs_dir: Path | None = None,
        static: StaticData | None = None, deps: SimDeps | None = None,
    ) -> "Simulation":
        static = (static or load_static()).for_mode(config.world_mode)
        deps = deps or SimDeps()
        run_id = run_id or new_run_id(config.seed)
        d = run_dir(runs_dir or cfg.RUNS, run_id)
        if (d / DB_NAME).exists():
            raise FileExistsError(f"run {run_id} already exists")
        population = deps.population or make_population(static)
        deps.population = population
        engine = deps.engine or make_engine(static, population, config.sensitivity)
        deps.engine = engine
        if deps.schedule is not None:
            schedule = deps.schedule
        else:
            from ..shocks.schedule import build_schedule

            schedule = build_schedule(config.seed, config.years, config.world_mode, config.security_events)
        metrics, latent, frame = await asyncio.to_thread(engine.init_country, config)
        info = static.sim["countries"]
        countries: dict[CountryId, CountryState] = {}
        frames: dict[CountryId, HouseholdFrame] = {}
        for c in COUNTRIES:
            frames[c] = frame.copy()
            parties.assign_starting(frames[c], static, config, c)
            citizens = {}
            if config.personas_per_country > 0:
                personas = await asyncio.to_thread(
                    population.sample_personas, frames[c], c, config.seed, config.personas_per_country
                )
                citizens = {p.id: p for p in personas}
            countries[c] = CountryState(
                id=c, name=info[c]["name"], label_party=c, levers=dict(static.baseline_levers),
                metrics={k: float(v) for k, v in metrics.items()}, latent=dict(latent), citizens=citizens,
            )
        world = WorldState(
            run_id=run_id, month=0, sim_date=sim_date(config.start_year, 0), seed=config.seed,
            run_config=config, countries=countries, shock_schedule=list(schedule),
        )
        if config.world_mode == "connected":
            external = deps.external or make_external(static, config.sensitivity)
            deps.external = external
            world.external = external.init(config)
        store = RunStore(d / DB_NAME)
        sim = cls(store, world, frames, {c: [] for c in COUNTRIES}, static, deps, world.model_dump_json())
        try:
            await sim._bootstrap()
        except BaseException:
            store.close()
            raise
        return sim

    @classmethod
    async def load(
        cls, run_id: str, *, runs_dir: Path | None = None, static: StaticData | None = None,
        deps: SimDeps | None = None,
    ) -> "Simulation":
        d = run_dir(runs_dir or cfg.RUNS, run_id)
        if not (d / DB_NAME).exists():
            raise FileNotFoundError(run_id)
        store = RunStore(d / DB_NAME)
        snap = store.latest_snapshot()
        if snap is None:
            store.close()
            raise RuntimeError(f"run {run_id} has no snapshot")
        store.truncate_after(snap.month, snap.last_event_id)
        world = WorldState.model_validate_json(snap.world_json)
        static = (static or load_static()).for_mode(world.run_config.world_mode)
        frames: dict[CountryId, HouseholdFrame] = {
            c: HouseholdFrame.from_bytes(snap.frames[c]) for c in COUNTRIES
        }
        raw = json.loads(snap.signals_json)
        signals: dict[CountryId, list[GovernanceSignals]] = {
            c: [GovernanceSignals(**s) for s in raw[c]] for c in COUNTRIES
        }
        sim = cls(store, world, frames, signals, static, deps or SimDeps(), snap.world_json)
        sim.state = "finished" if world.month >= sim.total_months else "paused"
        store.set_meta(state=sim.state, hold_reason="", month=str(world.month))
        return sim

    async def _bootstrap(self) -> None:
        """Month 0: seat the founding governments, record the baseline, take the first snapshot."""
        w = self.world
        self.emit("run.started", {"config": w.run_config})
        ctx = self._ctx()
        results = await asyncio.gather(
            *(self.governance.setup(ctx, c) for c in COUNTRIES), return_exceptions=True
        )
        for r in results:
            if isinstance(r, BaseException):
                raise r
        for c in COUNTRIES:
            self._record_metrics(c)
        await self._commit(snapshot=True, first=True)

    # ------------------------------------------------------------ events
    def emit(self, type: EventType, payload: dict[str, Any], country: CountryId | None = None) -> SimEvent:
        w = self.world
        w.last_event_id += 1
        ev = SimEvent(
            id=w.last_event_id, month=w.month, ts_sim=w.sim_date, ts_real=_now_iso(), country=country, type=type,
            payload=json.loads(to_json(payload)),
        )
        self._pending_events.append(ev)
        return ev

    def _ctx(self) -> SimContext:
        return SimContext(
            world=self.world, frames=self.frames, llm=self.gateway, emit=self.emit, static=self.static,
            config=self.world.run_config,
        )

    def _record_metrics(self, c: CountryId) -> None:
        cs = self.world.countries[c]
        self.emit("metrics.monthly", {"month": self.world.month, "metrics": cs.metrics}, c)
        self._pending_metrics.append((self.world.month, c, dict(cs.metrics)))

    # ------------------------------------------------------------ one month
    async def _step_month(self) -> None:
        w = self.world
        m = w.month + 1
        cfgc = w.run_config
        self._stage = 0.0
        self._sig_len = len(self.signals["R"])
        self._start_frames = {c: f.copy() for c, f in self.frames.items()}
        w.month = m
        w.sim_date = sim_date(cfgc.start_year, m)
        for s in w.shock_schedule:
            if s.start_month == m:
                self.emit("shock.started", {"shock": s})
            if s.start_month + s.duration_months == m:
                self.emit("shock.ended", {"shock": s})

        ctx = self._ctx()
        results = await asyncio.gather(
            *(self.governance.run_month(ctx, c) for c in COUNTRIES), return_exceptions=True
        )
        errors = [r for r in results if isinstance(r, BaseException)]
        if errors:
            raise next((e for e in errors if isinstance(e, HoldRun)), errors[0])
        self._stage = 0.5

        base = self.static.baseline_levers
        for c in COUNTRIES:
            cs = w.countries[c]
            new = effective_levers(base, cs.laws.values(), m)
            changed = {k: v for k, v in new.items() if cs.levers.get(k) != v}
            cs.levers = new
            if changed:
                self.emit("levers.changed", {"levers": changed}, c)

        sigs = {c: signals_for(w.countries[c], m) for c in COUNTRIES}
        for c in COUNTRIES:
            self.signals[c].append(sigs[c])
        shocks = self._shock_intensity(w.shock_schedule, m)
        shocks_by: dict[CountryId, dict[str, float]] = {c: shocks for c in COUNTRIES}
        ext_metrics: dict[CountryId, dict[str, float]] = {c: {} for c in COUNTRIES}
        if self.external is not None and w.external is not None:
            from ..contracts.interfaces import CountryEconomy
            from ..engine.external import merge_channels

            econ = {c: CountryEconomy(w.countries[c].metrics, w.countries[c].latent, w.countries[c].levers) for c in COUNTRIES}
            w.external, channels, ext_metrics = await asyncio.to_thread(
                self.external.step, w.external, econ, w.shock_schedule, m, w.seed
            )
            shocks_by = {c: merge_channels(shocks, channels[c]) for c in COUNTRIES}
            if m % 3 == 0:
                self.emit("external.updated", {"external": w.external})

        async def run_engine(c: CountryId) -> tuple[dict[str, float], dict[str, float], HouseholdFrame]:
            cs = w.countries[c]
            return await asyncio.to_thread(
                self.engine.step, {**cs.metrics, **ext_metrics[c]}, dict(cs.latent), self.frames[c], dict(cs.levers),
                shocks_by[c], m, w.seed, sigs[c],
            )

        async with activity.activity("Economic model"):
            stepped = await asyncio.gather(*(run_engine(c) for c in COUNTRIES))
        self._stage = 0.8
        before = self.frames
        self.frames = {}
        for c, (metrics, latent, frame) in zip(COUNTRIES, stepped, strict=True):
            cs = w.countries[c]
            cs.metrics = {k: float(v) for k, v in metrics.items()}
            cs.latent = {k: float(v) for k, v in latent.items()}
            self.frames[c] = frame
            self._record_metrics(c)
            if month_of_year(m) in self.static.sim["calendar"]["score_months"]:
                snap = score_snapshot(self.static, c, m, cs.metrics)
                cs.scores.append(snap)
                self.emit("score.snapshot", {"score": snap}, c)
            self._update_parties(cs, before, frame, m)
            self._update_life_feeds(cs, before[c], frame, m)
            self._trim(cs, m)
        self.emit("clock.month", {"month": m, "sim_date": w.sim_date})
        finished = m >= self.total_months
        if finished:
            self._finishing = True
            self.emit("run.finished", {})
        every = int(self.static.sim.get("snapshots", {}).get("every_months", 3))
        due = finished or self._save_requested or (every > 0 and m % every == 0)
        await self._commit(snapshot=due)
        if finished:
            self.state = "finished"
        self._save_requested = False
        self._stage = 1.0

    def _update_parties(self, cs: CountryState, before: dict[CountryId, HouseholdFrame], after: HouseholdFrame, m: int) -> None:
        """Party membership after the population step; personas follow their household when it switches."""
        rows, mix = self._arrivals(cs.id, before, len(after), m)
        mood = national_mood(cs, m)
        changed = parties.monthly(self.static, self.world.run_config, cs, before[cs.id], after, m, mood, rows, mix)
        if not changed.any():
            return
        updated = {}
        for cid, cit in cs.citizens.items():
            if changed[cit.household_id]:
                updated[cid] = switch_persona(cit, LEANS[int(after.lean[cit.household_id])], m, self.static)
        if updated:
            self.emit("citizens.updated", {"citizens": updated}, cs.id)

    def _arrivals(
        self, c: CountryId, before: dict[CountryId, HouseholdFrame], n: int, m: int
    ) -> tuple[np.ndarray | None, dict[str, float] | None]:
        """Rows taken over by migrants this month and the party mix they bring (connected mode)."""
        ext, metrics = self.world.external, self.world.countries[c].metrics
        share = metrics.get("net_migration_rate", 0.0) / 1000.0 / 12.0  # the same rows the population replaced
        if ext is None or share <= 0:
            return None, None
        origins = {f.source: f.migrants for f in ext.flows if f.target == c and f.migrants > 0}
        if not origins:
            return None, None
        return arrival_rows(self.world.seed, m, n, share), parties.origin_mix(origins, before)

    def _update_life_feeds(self, cs: CountryState, before: HouseholdFrame, after: HouseholdFrame, m: int) -> None:
        updated = {}
        for cid, cit in cs.citizens.items():
            events = self.population.life_events(before, after, cit.household_id, m)
            if events:
                cit.life_feed = (cit.life_feed + list(events))[-12:]
                updated[cid] = cit
        if updated:
            self.emit("citizens.updated", {"citizens": updated}, cs.id)

    def _trim(self, cs: CountryState, m: int) -> None:
        keep = int(self.static.sim.get("population", {}).get("posts_kept_in_state", 200))
        if len(cs.posts) > keep:
            cs.posts = cs.posts[-keep:]
        cs.votes = {k: v for k, v in cs.votes.items() if v.month >= m - 24}
        cs.bills = {k: b for k, b in cs.bills.items() if not (b.stage == "died" and _last_month(b) < m - 24)}

    # ------------------------------------------------------------ persistence
    def _meta(self) -> dict[str, str]:
        w = self.world
        overall = {c: s.overall for c in COUNTRIES if (s := (w.countries[c].scores or [None])[-1]) is not None}
        return {
            "state": "finished" if self._finishing else self.state, "hold_reason": self.hold_reason, "month": str(w.month),
            "total_months": str(self.total_months), "overall": json.dumps(overall),
            "config": w.run_config.model_dump_json(), "seed": str(w.seed), "label": w.run_config.label,
            "open_mode": str(int(w.run_config.open_mode)), "governance": w.run_config.governance,
            "llm_profile": w.run_config.llm_profile,
        }

    def _build_snapshot(self, world_json: str) -> SnapshotData:
        w = self.world
        sig = {c: [asdict(s) for s in self.signals[c]] for c in COUNTRIES}
        return SnapshotData(
            w.month, w.last_event_id, world_json, {c: self.frames[c].to_bytes() for c in COUNTRIES}, json.dumps(sig)
        )

    async def _commit(self, snapshot: bool, first: bool = False) -> None:
        """One transaction: events, metric rows, LLM calls, meta and (if due) the snapshot."""
        w = self.world
        world_json = await asyncio.to_thread(w.model_dump_json)
        meta = self._meta()
        if first:
            meta["created_at"] = _now_iso()
        events, metrics = self._pending_events, self._pending_metrics
        llm, self._pending_llm = self._pending_llm, []
        batch = Batch(events=list(events), metrics=list(metrics), llm_calls=llm, meta=meta)

        def write() -> None:
            if snapshot:
                batch.snapshot = self._build_snapshot(world_json)
            self.store.commit(batch)

        try:
            await asyncio.to_thread(write)
        except BaseException:
            self._pending_llm = llm + self._pending_llm
            raise
        self.committed_json = world_json
        self.committed_month, self.committed_date = w.month, w.sim_date
        self._pending_events, self._pending_metrics = [], []
        if events:
            for fn in list(self.listeners):
                try:
                    fn(batch.events)
                except Exception:
                    log.exception("event listener failed")

    def _rollback(self) -> None:
        """Back to the last committed month; discards this month's uncommitted events and metric rows."""
        self.world = WorldState.model_validate_json(self.committed_json)
        self._finishing = False
        if self._start_frames is not None:
            self.frames = self._start_frames
        for c in COUNTRIES:
            del self.signals[c][self._sig_len:]
        self._pending_events, self._pending_metrics = [], []

    # ------------------------------------------------------------ run control
    def _target_seconds(self) -> float:
        return self.world.run_config.minutes_per_year * 60.0 / 12.0

    async def _loop(self) -> None:
        try:
            while True:
                t0 = self.clock.now()
                self._month_t0 = t0
                await self._step_month()
                if self.state == "finished":
                    return
                if self._pause_requested:
                    await self._do_pause()
                    return
                sleep = self.pacer.settle(self.clock.now() - t0, self._target_seconds())
                if sleep > 0:
                    self._wake.clear()
                    await self.clock.sleep(sleep, self._wake)
                    if self._pause_requested:
                        await self._do_pause()
                        return
        except asyncio.CancelledError:
            self._rollback()
            raise
        except HoldRun as e:
            self._rollback()
            await self._stop_with("holding", "llm.warning", {"message": str(e) or "held", "provider": "gateway"}, e)
        except Exception as e:
            log.exception("simulation error")
            self._rollback()
            await self._stop_with("error", "run.error", {"message": f"{type(e).__name__}: {e}"}, e)
        finally:
            self._month_t0 = None

    async def _stop_with(self, state: RunState, ev: EventType, payload: dict[str, Any], exc: Exception) -> None:
        self.state = state
        self.hold_reason = str(exc) or state
        self.emit(ev, payload)
        try:
            await self._commit(snapshot=False)
        except Exception:
            log.exception("could not record %s", state)

    async def _do_pause(self) -> None:
        self.state = "paused"
        self._pause_requested = False
        self.emit("run.paused", {})
        await self._commit(snapshot=True)

    async def resume(self) -> None:
        if self.state in ("running", "finished"):
            return
        self.state = "running"
        self.hold_reason = ""
        self._pause_requested = False
        self.emit("run.resumed", {})
        await self._commit(snapshot=False)
        self._task = asyncio.create_task(self._loop())

    def request_pause(self) -> None:
        """Ask the loop to stop at the next month boundary (synchronous; in-flight work still finishes)."""
        if self.state == "running":
            self._pause_requested = True
            self._wake.set()

    async def pause(self) -> None:
        """Stop at the next month boundary. Returns once paused."""
        if self.state != "running" or self._task is None:
            return
        self.request_pause()
        await asyncio.shield(self._task)

    async def save(self) -> None:
        if self.state == "running":
            self._save_requested = True
            return
        await self._commit(snapshot=True)

    async def run_to_end(self) -> None:
        """Run (headless) until finished, held or failed."""
        await self.resume()
        if self._task is not None:
            await self._task

    async def wait_idle(self) -> None:
        if self._task is not None:
            await asyncio.shield(self._task)

    def set_minutes_per_year(self, value: float) -> None:
        if value < 0:
            raise ValueError("minutes_per_year must be >= 0")
        self.world.run_config.minutes_per_year = value
        self._wake.set()

    def set_profile(self, profile: str) -> None:
        if self.state == "running":
            raise RuntimeError("the LLM profile can only change while paused or holding")
        self.world.run_config.llm_profile = profile  # type: ignore[assignment]
        self.gateway = self._build_gateway(profile)

    async def close(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        self.store.close()

    # ------------------------------------------------------------ views
    def status(self) -> RunStatus:
        w = self.world
        target = self._target_seconds()
        if self.state == "running" and self._month_t0 is not None:
            progress = min(1.0, (self.clock.now() - self._month_t0) / target) if target > 0 else self._stage
        else:
            progress = 0.0 if self.state != "finished" else 1.0
        waiting = activity.active_labels() if self.state == "running" else []
        if self._pause_requested and self.state == "running":
            waiting = ["Pausing at month end", *waiting]
        try:
            llm = self.gateway.status()
        except Exception:
            llm = None
        return RunStatus(
            run_id=w.run_id, state=self.state, hold_reason=self.hold_reason, month=self.committed_month,
            sim_date=self.committed_date,
            total_months=self.total_months, minutes_per_year=w.run_config.minutes_per_year, month_progress=progress,
            waiting_on=waiting, behind_seconds=round(self.pacer.behind, 2), seed=w.seed,
            open_mode=w.run_config.open_mode, world_mode=w.run_config.world_mode, llm=llm,
        )

    def committed_world_json(self) -> str:
        """World as of the last committed month (consistent with the published events)."""
        return self.committed_json
