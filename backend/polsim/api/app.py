"""FastAPI app implementing docs/API.md. Bind to 127.0.0.1 only (scripts/dev.ps1 does)."""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ..clock.simulation import SimDeps
from ..config import ROOT, StaticData
from ..contracts.api import (
    AttributionPayload,
    CountryInfo,
    EventsPage,
    MetaPayload,
    ParameterGroup,
    RunSummary,
    SeriesPayload,
)
from ..contracts.common import Contract
from ..contracts.events import LLMStatus, RunStatus
from ..contracts.world import LLMProfile, RunConfig
from ..state.store import valid_run_id
from .manager import ApiError, RunManager

ALLOWED_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "[::1]", "testserver"]
DOC_FILES = {"methodology": ("docs/METHODOLOGY.md", "docs/methodology.md")}


class SpeedBody(Contract):
    minutes_per_year: float


class ProfileBody(Contract):
    llm_profile: LLMProfile


def create_app(
    runs_dir: Path | None = None, static: StaticData | None = None,
    deps_factory: Callable[[RunConfig], SimDeps] | None = None,
) -> FastAPI:
    manager = RunManager(runs_dir=runs_dir, static=static, deps_factory=deps_factory)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        manager.hub.start()
        try:
            yield
        finally:
            await manager.hub.stop()
            await manager.shutdown()

    app = FastAPI(title="PolSim", lifespan=lifespan)
    app.state.manager = manager
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
    app.add_middleware(
        CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["*"], allow_headers=["*"]
    )

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status)

    def raw_json(text: str) -> Response:
        return Response(content=text, media_type="application/json")

    # ------------------------------------------------------------ static data
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        sim = manager.sim
        llm = sim.status().llm if sim is not None else None
        llm = llm or LLMStatus(profile=RunConfig().llm_profile)
        return {"status": "ok", "llm": llm.model_dump(mode="json")}

    @app.get("/api/meta", response_model=MetaPayload)
    def meta() -> MetaPayload:
        s = manager.static
        return MetaPayload(
            countries=[
                CountryInfo(id=c, name=v["name"], party_name=v["party_name"], color=v["color"])
                for c, v in s.sim["countries"].items()
            ],
            metrics=list(s.metrics.values()), metric_baselines=s.baseline_metrics, levers=list(s.levers.values()),
            factions=list(s.factions.values()), presets=list(s.presets.values()), default_config=RunConfig(),
        )

    @app.get("/api/catalog")
    def catalog() -> Response:
        import json

        return raw_json(json.dumps([e.model_dump(mode="json") for e in manager.static.catalog.values()]))

    @app.get("/api/parameters", response_model=list[ParameterGroup])
    def parameters() -> list[ParameterGroup]:
        groups: dict[str, list[Any]] = {}
        for p in manager.static.parameters.values():
            groups.setdefault(p.id.split(".", 1)[0], []).append(p)
        return [ParameterGroup(module=m, parameters=ps) for m, ps in groups.items()]

    @app.get("/api/docs/{name}")
    def docs(name: str) -> dict[str, str]:
        if name == "constitution":
            return {"markdown": manager.static.constitution}
        for rel in DOC_FILES.get(name, ()):
            path = ROOT / rel
            if path.exists():
                return {"markdown": path.read_text(encoding="utf-8")}
        raise HTTPException(404, "unknown document")

    # ------------------------------------------------------------ state
    @app.get("/api/state")
    def state() -> Response:
        return raw_json(manager.state_json())

    @app.get("/api/series", response_model=SeriesPayload)
    async def series(metrics: str | None = Query(default=None)) -> SeriesPayload:
        wanted = [m for m in metrics.split(",") if m] if metrics else None
        return await manager.series(wanted)

    @app.get("/api/laws/{law_id}/attribution", response_model=AttributionPayload)
    async def attribution(law_id: str) -> AttributionPayload:
        return await manager.attribution(law_id)

    # ------------------------------------------------------------ run control
    @app.post("/api/run/start", response_model=RunStatus)
    async def start(config: RunConfig) -> RunStatus:
        return await manager.start(config)

    @app.post("/api/run/pause", response_model=RunStatus)
    async def pause() -> RunStatus:
        return await manager.pause()

    @app.post("/api/run/resume", response_model=RunStatus)
    async def resume() -> RunStatus:
        return await manager.resume()

    @app.post("/api/run/save", response_model=RunStatus)
    async def save() -> RunStatus:
        return await manager.save()

    @app.post("/api/run/speed", response_model=RunStatus)
    async def speed(body: SpeedBody) -> RunStatus:
        return await manager.speed(body.minutes_per_year)

    @app.post("/api/run/profile", response_model=RunStatus)
    async def profile(body: ProfileBody) -> RunStatus:
        return await manager.profile(body.llm_profile)

    # ------------------------------------------------------------ runs
    @app.get("/api/runs", response_model=list[RunSummary])
    async def runs() -> list[RunSummary]:
        return await asyncio.to_thread(manager.list_runs)

    @app.post("/api/runs/{run_id}/load")
    async def load(run_id: str) -> Response:
        return raw_json(await manager.load(run_id))

    @app.delete("/api/runs/{run_id}")
    async def delete(run_id: str) -> dict[str, bool]:
        await manager.delete(run_id)
        return {"ok": True}

    @app.get("/api/runs/{run_id}/events", response_model=EventsPage)
    async def events(run_id: str, after: int = 0, limit: int = 5000) -> EventsPage:
        return await manager.events(run_id, after, limit)

    # ------------------------------------------------------------ websocket
    @app.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        origin = websocket.headers.get("origin")
        if origin is not None and origin not in ALLOWED_ORIGINS and not origin.startswith(
            ("http://127.0.0.1:", "http://localhost:")
        ):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        hub = manager.hub
        queue = hub.connect()

        async def writer() -> None:
            while True:
                try:
                    text = await asyncio.wait_for(queue.get(), timeout=5.0)
                except TimeoutError:
                    if queue not in hub.clients:  # dropped for being too slow
                        await websocket.close(code=1013)
                        return
                    continue
                await websocket.send_text(text)

        task = asyncio.create_task(writer())
        try:
            while True:
                await websocket.receive_text()  # client messages are ignored; this detects disconnects
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            task.cancel()
            hub.disconnect(queue)

    # run ids are validated in the manager; this guards the path parameter shape early
    @app.middleware("http")
    async def _guard_run_ids(request: Request, call_next: Callable[..., Any]) -> Response:
        parts = request.url.path.split("/")
        if len(parts) > 3 and parts[1:3] == ["api", "runs"] and parts[3] and not valid_run_id(parts[3]):
            return JSONResponse({"detail": "invalid run id"}, status_code=400)
        return await call_next(request)

    return app


app = create_app()
