"""RunManager: the single active simulation plus everything the REST layer needs around it."""

import asyncio
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import config as cfg
from ..clock.simulation import SimDeps, Simulation
from ..config import StaticData, load_static
from ..contracts.api import (
    AttributionPayload,
    AttributionPoint,
    EventsPage,
    ExportStatus,
    RunSummary,
    SeriesPayload,
)
from ..contracts.common import COUNTRIES, CountryId
from ..contracts.events import RunStatus
from ..contracts.world import RunConfig
from ..state.store import DB_NAME, RunStore, read_meta, run_dir, valid_run_id
from .export import ATTRIBUTION_METRICS, build_export, export_filename
from .hub import Hub

ATTRIBUTION_BUCKET_MONTHS = 12


class ApiError(Exception):
    def __init__(self, status: int, detail: str):
        self.status, self.detail = status, detail


class RunManager:
    def __init__(
        self, runs_dir: Path | None = None, static: StaticData | None = None,
        deps_factory: Callable[[RunConfig], SimDeps] | None = None,
    ):
        self._runs_dir = runs_dir
        self.static = static or load_static()
        self.deps_factory = deps_factory
        self.sim: Simulation | None = None
        self.hub = Hub(self.status)
        self._lock = asyncio.Lock()
        self._attr_cache: dict[tuple[Any, ...], Any] = {}
        self._attr_locks: dict[tuple[Any, ...], asyncio.Lock] = {}
        self._exports: dict[str, ExportStatus] = {}
        self._export_task: asyncio.Task[None] | None = None

    @property
    def runs_dir(self) -> Path:
        return self._runs_dir or cfg.RUNS

    # ------------------------------------------------------------ status
    def status(self) -> RunStatus:
        if self.sim is None:
            return RunStatus()
        return self.sim.status()

    def state_json(self) -> str:
        world = self.sim.committed_world_json() if self.sim is not None else "null"
        return f'{{"status":{self.status().model_dump_json()},"world":{world}}}'

    def _need_sim(self) -> Simulation:
        if self.sim is None:
            raise ApiError(409, "no run is loaded")
        return self.sim

    async def _attach(self, sim: Simulation) -> None:
        if self.sim is not None:
            await self._detach()
        self.sim = sim
        sim.listeners.append(self.hub.publish_events)
        self._attr_cache.clear()

    async def _detach(self) -> None:
        sim, self.sim = self.sim, None
        if sim is not None:
            if sim.state == "running":
                await sim.pause()
            await sim.close()

    # ------------------------------------------------------------ control
    async def start(self, config: RunConfig) -> RunStatus:
        async with self._lock:
            if self.sim is not None and self.sim.state == "running":
                raise ApiError(409, "a run is in progress; pause it first")
            deps = self.deps_factory(config) if self.deps_factory else None
            try:
                sim = await Simulation.create(config, runs_dir=self.runs_dir, static=self.static, deps=deps)
            except ModuleNotFoundError as e:
                raise ApiError(500, f"missing component: {e.name}") from e
            await self._attach(sim)
            await sim.resume()
            return sim.status()

    async def load(self, run_id: str) -> str:
        if not valid_run_id(run_id):
            raise ApiError(400, "invalid run id")
        async with self._lock:
            if self.sim is not None and self.sim.run_id == run_id and self.sim.state != "running":
                return self.state_json()
            if not (run_dir(self.runs_dir, run_id) / DB_NAME).exists():
                raise ApiError(404, "run not found")
            if self.sim is not None:
                await self._detach()
            deps = None
            if self.deps_factory:
                cfg_json = read_meta(run_dir(self.runs_dir, run_id) / DB_NAME).get("config")
                if cfg_json:
                    deps = self.deps_factory(RunConfig.model_validate_json(cfg_json))
            try:
                sim = await Simulation.load(run_id, runs_dir=self.runs_dir, static=self.static, deps=deps)
            except ModuleNotFoundError as e:
                raise ApiError(500, f"missing component: {e.name}") from e
            await self._attach(sim)
            return self.state_json()

    async def pause(self) -> RunStatus:
        sim = self._need_sim()
        try:
            await asyncio.wait_for(sim.pause(), timeout=2.0)
        except TimeoutError:
            pass  # still finishing the month; the websocket delta reports when it has paused
        return sim.status()

    async def resume(self) -> RunStatus:
        sim = self._need_sim()
        if sim.state == "finished":
            raise ApiError(409, "run is finished")
        await sim.resume()
        return sim.status()

    async def save(self) -> RunStatus:
        sim = self._need_sim()
        await sim.save()
        return sim.status()

    async def speed(self, minutes_per_year: float) -> RunStatus:
        sim = self._need_sim()
        if minutes_per_year < 0:
            raise ApiError(422, "minutes_per_year must be >= 0")
        sim.set_minutes_per_year(minutes_per_year)
        return sim.status()

    async def profile(self, profile: str) -> RunStatus:
        sim = self._need_sim()
        if sim.state not in ("paused", "holding", "error"):
            raise ApiError(409, "the LLM profile can only change while paused or holding")
        sim.set_profile(profile)
        return sim.status()

    async def shutdown(self) -> None:
        sim = self.sim
        if sim is not None and sim.state == "running":
            try:
                await asyncio.wait_for(sim.pause(), timeout=10.0)
            except TimeoutError:
                pass
        if sim is not None:
            await sim.close()
        self.sim = None

    # ------------------------------------------------------------ runs
    def list_runs(self) -> list[RunSummary]:
        out: list[RunSummary] = []
        root = self.runs_dir
        if not root.exists():
            return out
        for d in sorted(root.iterdir()):
            if not d.is_dir() or not valid_run_id(d.name):
                continue
            meta = read_meta(d / DB_NAME)
            if not meta.get("config"):
                continue
            state = meta.get("state", "paused")
            if state in ("running", "holding"):
                state = "paused"  # a run on disk that is not active was stopped (or crashed); it loads at a snapshot
            summary = RunSummary(
                run_id=d.name, label=meta.get("label", ""), created_at=meta.get("created_at", ""),
                seed=int(meta.get("seed", 0)), month=int(meta.get("month", 0)),
                total_months=int(meta.get("total_months", 0)), state=state, open_mode=meta.get("open_mode") == "1",
                world_mode=_load_json(meta.get("config")).get("world_mode", "isolated"),  # type: ignore[arg-type]
                governance=meta.get("governance", ""), llm_profile=meta.get("llm_profile", ""),
                overall=_load_json(meta.get("overall")),
            )
            if self.sim is not None and self.sim.run_id == d.name:
                st = self.sim.status()
                summary.state, summary.month = st.state, st.month
                summary.overall = {
                    c: s[-1].overall for c in COUNTRIES if (s := self.sim.world.countries[c].scores)
                }
            out.append(summary)
        return sorted(out, key=lambda r: r.created_at, reverse=True)

    async def delete(self, run_id: str) -> None:
        if not valid_run_id(run_id):
            raise ApiError(400, "invalid run id")
        async with self._lock:
            d = run_dir(self.runs_dir, run_id)
            if not d.is_dir():
                raise ApiError(404, "run not found")
            if self.sim is not None and self.sim.run_id == run_id:
                if self.sim.state == "running":
                    raise ApiError(409, "pause the run before deleting it")
                await self._detach()
            await asyncio.to_thread(shutil.rmtree, d, True)

    # ------------------------------------------------------------ export
    def export_path(self, run_id: str) -> Path:
        return run_dir(self.runs_dir, run_id) / "export.html"

    def export_status(self, run_id: str) -> ExportStatus:
        return self._exports.get(run_id, ExportStatus())

    async def start_export(self, run_id: str, docs: dict[str, str]) -> ExportStatus:
        """Build the run's HTML file in the background. The run must be stopped; other runs may keep going."""
        if not valid_run_id(run_id):
            raise ApiError(400, "invalid run id")
        if self._export_task is not None and not self._export_task.done():
            if self.export_status(run_id).state == "building":
                return self.export_status(run_id)
            raise ApiError(409, "another export is in progress; wait for it to finish")
        path = run_dir(self.runs_dir, run_id) / DB_NAME
        if not path.exists():
            raise ApiError(404, "run not found")
        active = self.sim if self.sim is not None and self.sim.run_id == run_id else None
        if active is not None and active.state == "running":
            raise ApiError(409, "pause the run before exporting it")
        if active is not None:
            await active.save()  # the copy below starts from the last snapshot
        st = self._exports[run_id] = ExportStatus(state="building", detail="Starting")

        def progress(p: float, detail: str) -> None:
            st.progress, st.detail = round(p, 3), detail

        async def work() -> None:
            sim: Simulation | None = None
            try:
                # A separate copy, so loading, deleting or resuming the run in the app cannot change it midway.
                sim = await Simulation.load(run_id, runs_dir=self.runs_dir, static=self.static)
                st.filename = export_filename(sim.world.run_config, run_id)
                await asyncio.to_thread(build_export, sim, self.export_path(run_id), docs, progress)
                st.state = "ready"
            except Exception as e:
                st.state, st.detail = "error", str(e) or type(e).__name__
            finally:
                if sim is not None:
                    await sim.close()

        self._export_task = asyncio.create_task(work())
        return st

    async def events(self, run_id: str, after: int, limit: int) -> EventsPage:
        if not valid_run_id(run_id):
            raise ApiError(400, "invalid run id")
        limit = max(1, min(limit, 20000))
        if self.sim is not None and self.sim.run_id == run_id:
            events = await asyncio.to_thread(self.sim.store.events, after, limit)
        else:
            path = run_dir(self.runs_dir, run_id) / DB_NAME
            if not path.exists():
                raise ApiError(404, "run not found")

            def read() -> list[Any]:
                store = RunStore(path)
                try:
                    return store.events(after, limit)
                finally:
                    store.close()

            events = await asyncio.to_thread(read)
        return EventsPage(events=events, next_after=events[-1].id if len(events) == limit else None)

    async def series(self, metrics: list[str] | None) -> SeriesPayload:
        if self.sim is None:
            return SeriesPayload(months=[], series={c: {} for c in COUNTRIES})
        return await asyncio.to_thread(self.sim.store.series, metrics)

    # ------------------------------------------------------------ attribution
    async def attribution(self, law_id: str) -> AttributionPayload:
        sim = self._need_sim()
        country: CountryId | None = None
        for c in COUNTRIES:
            if law_id in sim.world.countries[c].laws:
                country = c
                break
        if country is None:
            raise ApiError(404, "law not found")
        through = sim.committed_month
        connected = sim.world.run_config.world_mode == "connected"
        # connected: the other countries' laws and states matter too, so the cache is keyed by the exact month
        key = (sim.run_id, law_id, through if connected else through // ATTRIBUTION_BUCKET_MONTHS)
        lock = self._attr_locks.setdefault(key, asyncio.Lock())
        async with lock:
            if key in self._attr_cache:
                return self._attr_cache[key]
            cs = sim.world.countries[country]
            laws = [law.model_copy(deep=True) for law in cs.laws.values()]
            schedule = [s.model_copy(deep=True) for s in sim.world.shock_schedule]
            signals = list(sim.signals[country][:through])
            config = sim.world.run_config.model_copy(deep=True)
            engine = sim.engine

            all_laws = {c: [x.model_copy(deep=True) for x in sim.world.countries[c].laws.values()] for c in COUNTRIES}
            all_signals = {c: list(sim.signals[c][:through]) for c in COUNTRIES}

            def compute() -> AttributionPayload:
                if connected:
                    actual = engine.counterfactual_world(config, all_laws, schedule, all_signals, through, None)[country]
                    without = engine.counterfactual_world(
                        config, all_laws, schedule, all_signals, through, (country, law_id)
                    )[country]
                else:
                    actual = engine.counterfactual(config, laws, schedule, signals, through, None)
                    without = engine.counterfactual(config, laws, schedule, signals, through, law_id)
                points: list[AttributionPoint] = []
                for metric in ATTRIBUTION_METRICS:
                    if metric in actual and metric in without:
                        a, b = list(actual[metric]), list(without[metric])
                        points.append(
                            AttributionPoint(
                                metric=metric, months=list(range(len(a))), actual=a, without_law=b,
                                effect_final=a[-1] - b[-1] if a and b else 0.0,
                            )
                        )
                return AttributionPayload(law_id=law_id, country=country, through_month=through, points=points)

            result = await asyncio.to_thread(compute)
            self._attr_cache[key] = result
            return result


def _load_json(raw: str | None) -> dict[Any, float]:
    import json

    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}
