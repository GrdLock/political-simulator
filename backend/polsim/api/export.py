"""Exports one run as a single HTML file: the dashboard itself plus all of the run's data.

The page template comes from `pnpm build:export` (one file, nothing loaded from the network). Data is embedded as gzip +
base64 blocks: `core` (everything the pages need at once), `attribution` (law effects, computed here because the
file has no server to ask) and `events-N` (pages of the event log, read by Replay)."""

import base64
import gzip
import html
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..clock.simulation import Simulation, make_engine, make_population
from ..config import ROOT, StaticData, load_static
from ..contracts.api import CountryInfo, MetaPayload, ParameterGroup, RunSummary
from ..contracts.common import COUNTRIES
from ..contracts.world import RunConfig

FRONTEND = ROOT / "frontend"
TEMPLATE = FRONTEND / "dist-export" / "index.html"
MARKER = "<!--polsim-data-->"
EVENTS_PER_PAGE = 5000
ATTRIBUTION_METRICS = [
    "gdp_per_capita", "unemployment", "median_income", "poverty_rate", "coverage_rate", "violent_crime",
    "debt_to_gdp", "life_satisfaction", "civil_liberties", "economic_freedom", "emissions",
]
Progress = Callable[[float, str], None]


class ExportError(RuntimeError):
    pass


# ---------------------------------------------------------------- payloads shared with the API
def meta_payload(s: StaticData) -> MetaPayload:
    return MetaPayload(
        countries=[
            CountryInfo(id=c, name=v["name"], party_name=v["party_name"], color=v["color"])
            for c, v in s.sim["countries"].items()
        ],
        metrics=list(s.metrics.values()), metric_baselines=s.baseline_metrics, levers=list(s.levers.values()),
        factions=list(s.factions.values()), presets=list(s.presets.values()), default_config=RunConfig(security_events=True),
    )


def parameter_groups(s: StaticData) -> list[ParameterGroup]:
    groups: dict[str, list[Any]] = {}
    for p in s.parameters.values():
        groups.setdefault(p.id.split(".", 1)[0], []).append(p)
    return [ParameterGroup(module=m, parameters=ps) for m, ps in groups.items()]


# ---------------------------------------------------------------- page template
def _stale() -> bool:
    if not TEMPLATE.exists():
        return True
    built = TEMPLATE.stat().st_mtime
    inputs = [FRONTEND / "index.html", FRONTEND / "vite.export.config.ts", *(FRONTEND / "src").rglob("*")]
    return any(p.is_file() and p.stat().st_mtime > built for p in inputs if p.exists())


def ensure_template() -> str:
    """The page template, built on first use and again whenever the dashboard's source is newer."""
    if _stale():
        pnpm = shutil.which("pnpm")
        if pnpm is None:
            raise ExportError("pnpm was not found. Install it, or run `pnpm build:export` in frontend once.")
        done = subprocess.run(
            [pnpm, "build:export"], cwd=FRONTEND, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
        )
        if done.returncode or not TEMPLATE.exists():
            raise ExportError(f"The page template could not be built: {(done.stderr or done.stdout).strip()[-400:]}")
    text = TEMPLATE.read_text(encoding="utf-8")
    if text.count(MARKER) != 1:
        raise ExportError("The page template has no data marker. Run `pnpm build:export` in frontend.")
    return text


# ---------------------------------------------------------------- law effects
_W: dict[str, Any] = {}


def _init_worker(args: dict[str, Any]) -> None:
    config: RunConfig = args["config"]
    static = load_static().for_mode(config.world_mode)
    _W.update(args, engine=make_engine(static, make_population(static), config.sensitivity))


def _replay(job: tuple[str, str | None]) -> tuple[str, str | None, dict[str, dict[str, list[float]]]]:
    """Metric history without law `job[1]` of country `job[0]` (None: nothing removed), per country needed."""
    c, law_id = job
    eng, through, cfg = _W["engine"], _W["through"], _W["config"]
    if cfg.world_mode == "connected":
        res = eng.counterfactual_world(
            cfg, _W["laws"], _W["schedule"], _W["signals"], through, None if law_id is None else (c, law_id)
        )
        out = {k: res[k] for k in (COUNTRIES if law_id is None else (c,))}
    else:
        out = {c: eng.counterfactual(cfg, _W["laws"][c], _W["schedule"], _W["signals"][c], through, law_id)}
    small = {k: {m: [float(f"{x:.7g}") for x in v[m]] for m in ATTRIBUTION_METRICS if m in v} for k, v in out.items()}
    return c, law_id, small


def law_effects(sim: Simulation, progress: Progress, workers: int | None = None) -> dict[str, Any]:
    """{actual: {country: {metric: values}}, without: {law id: {country, values: {metric: values}}}}."""
    w = sim.world
    through = sim.committed_month
    args = {
        "config": w.run_config, "through": through, "schedule": w.shock_schedule,
        "laws": {c: list(w.countries[c].laws.values()) for c in COUNTRIES},
        "signals": {c: list(sim.signals[c][:through]) for c in COUNTRIES},
    }
    jobs: list[tuple[str, str | None]] = [(c, None) for c in COUNTRIES]
    if w.run_config.world_mode == "connected":
        jobs = jobs[:1]  # one joint replay covers all three countries
    jobs += [(c, law) for c in COUNTRIES for law in w.countries[c].laws]
    out: dict[str, Any] = {"through_month": through, "actual": {}, "without": {}}

    def keep(res: tuple[str, str | None, dict[str, dict[str, list[float]]]], done: int) -> None:
        c, law_id, vals = res
        if law_id is None:
            out["actual"].update(vals)
        else:
            out["without"][law_id] = {"country": c, "values": vals[c]}
        progress(done / len(jobs), f"Calculating law effects: {done} of {len(jobs)}")

    n = workers if workers is not None else max(1, min(len(jobs), (os.cpu_count() or 2) - 2, 12))
    if n <= 1:
        _init_worker(args)
        for i, j in enumerate(jobs):
            keep(_replay(j), i + 1)
    else:
        with ProcessPoolExecutor(max_workers=n, initializer=_init_worker, initargs=(args,)) as pool:
            for i, fut in enumerate(as_completed([pool.submit(_replay, j) for j in jobs])):
                keep(fut.result(), i + 1)
    return out


# ---------------------------------------------------------------- assembly
def _block(name: str, text: str) -> str:
    data = base64.b64encode(gzip.compress(text.encode(), 9, mtime=0)).decode("ascii")
    return f'<script type="application/octet-stream" data-polsim="{name}">{data}</script>\n'


def export_filename(config: RunConfig, run_id: str) -> str:
    label = re.sub(r"[^a-z0-9]+", "-", config.label.lower()).strip("-")[:40]
    return f"polsim-{label or f'seed-{config.seed}'}-{run_id[-4:]}.html"


def build_export(sim: Simulation, out: Path, docs: dict[str, str], progress: Progress, workers: int | None = None) -> Path:
    """Write the self-contained page for `sim` (which must not be running) to `out`."""
    progress(0.0, "Preparing the page")
    template = ensure_template()
    effects = law_effects(sim, lambda p, t: progress(0.02 + 0.83 * p, t), workers)

    progress(0.86, "Packing the event log")
    blocks: list[str] = []
    pages: list[list[int]] = []
    after = 0
    last = sim.world.last_event_id  # the run may be resumed meanwhile; export only what this copy holds
    while events := [e for e in sim.store.events(after, EVENTS_PER_PAGE) if e.id <= last]:
        blocks.append(_block(f"events-{len(pages)}", "[" + ",".join(e.model_dump_json() for e in events) + "]"))
        pages.append([events[0].id, events[-1].id])
        after = events[-1].id

    progress(0.96, "Writing the file")
    w = sim.world
    status = sim.status().model_copy(deep=True)
    if status.llm is not None:  # whether services answer right now says nothing about the finished run
        status.llm.ollama = status.llm.claude_cli = status.llm.anthropic_api = "unused"
        status.llm.warnings = []
        status.llm.in_flight = status.llm.queued = 0
    cfg = w.run_config
    info = sim.store.meta()
    summary = RunSummary(
        run_id=w.run_id, label=cfg.label, created_at=info.get("created_at", ""), seed=w.seed, month=sim.committed_month,
        total_months=sim.total_months, state=sim.state, open_mode=cfg.open_mode, world_mode=cfg.world_mode,
        governance=cfg.governance, llm_profile=cfg.llm_profile,
        overall={c: s[-1].overall for c in COUNTRIES if (s := w.countries[c].scores)},
    )
    static = load_static()
    series = sim.store.series()
    n = sum(1 for m in series.months if m <= sim.committed_month)
    series.months = series.months[:n]
    series.series = {c: {k: v[:n] for k, v in ms.items()} for c, ms in series.series.items()}
    core = {
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "meta": meta_payload(static).model_dump(mode="json"),
        "catalog": [e.model_dump(mode="json") for e in static.catalog.values()],
        "parameters": [g.model_dump(mode="json") for g in parameter_groups(static)],
        "docs": docs, "status": status.model_dump(mode="json"), "world": json.loads(sim.committed_world_json()),
        "series": series.model_dump(mode="json"), "summary": summary.model_dump(mode="json"),
        "event_pages": pages,
    }
    data = _block("core", json.dumps(core)) + _block("attribution", json.dumps(effects)) + "".join(blocks)
    title = html.escape(f"PolSim: {cfg.label or f'seed {cfg.seed}'}")
    page = template.replace("<title>PolSim</title>", f"<title>{title}</title>", 1).replace(MARKER, data, 1)
    tmp = out.with_suffix(".tmp")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(page, encoding="utf-8", newline="\n")
    tmp.replace(out)
    progress(1.0, "Ready")
    return out


__all__ = [
    "ATTRIBUTION_METRICS", "ExportError", "build_export", "export_filename", "meta_payload", "parameter_groups",
]
