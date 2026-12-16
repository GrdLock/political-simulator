"""Headless batch runs: many seeds at maximum speed, optionally in parallel processes."""

import asyncio
import csv
import json
import os
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from ..config import StaticData, load_static
from ..contracts.common import COUNTRIES
from ..contracts.world import RunConfig
from .scores import category_scores, overall
from .simulation import Simulation

KEY_METRICS = [
    "gdp_per_capita", "unemployment", "median_income", "poverty_rate", "coverage_rate", "violent_crime",
    "debt_to_gdp", "life_satisfaction", "civil_liberties", "economic_freedom", "emissions",
]

CONNECTED_METRICS = ["population_millions", "net_migration_rate", "exports_gdp", "imports_gdp", "trade_balance", "foreign_relations"]


async def _run(config: RunConfig, runs_dir: Path, run_id: str, static: StaticData) -> dict[str, Any]:
    sim = await Simulation.create(config, run_id=run_id, runs_dir=runs_dir, static=static)
    try:
        await sim.run_to_end()
        out: dict[str, Any] = {
            "seed": config.seed, "run_id": run_id, "state": sim.state,
            "error": "" if sim.state == "finished" else sim.hold_reason, "countries": {},
        }
        rows = sim.store.metric_rows()
        for c in COUNTRIES:
            final = sim.world.countries[c].metrics
            traj = [
                [month, overall(static, m, "balanced")]
                for month, country, m in rows
                if country == c and (month % 3 == 0)
            ]
            out["countries"][c] = {
                "overall": {p: overall(static, final, p) for p in static.presets},
                "categories": category_scores(static, final),
                "metrics": {k: final[k] for k in [*KEY_METRICS, *CONNECTED_METRICS] if k in final},
                "trajectory": traj,
            }
        return out
    finally:
        await sim.close()


def run_one(args: tuple[dict[str, Any], str, str]) -> dict[str, Any]:
    """Process-pool entry point (arguments are plain data so they pickle)."""
    config_data, runs_dir, run_id = args
    config = RunConfig(**config_data)
    try:
        return asyncio.run(_run(config, Path(runs_dir), run_id, load_static()))
    except Exception as e:  # report per-seed failures instead of losing the batch
        return {"seed": config.seed, "run_id": run_id, "state": "error", "error": f"{type(e).__name__}: {e}",
                "countries": {}}


def run_batch(
    configs: list[RunConfig], out_dir: Path, parallel: bool, progress: Callable[[str], None] = print,
    workers: int | None = None,
) -> list[dict[str, Any]]:
    runs_dir = out_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    jobs = [(c.model_dump(mode="json"), str(runs_dir), f"seed-{c.seed}") for c in configs]
    results: list[dict[str, Any]] = []
    t0 = time.time()

    def done(r: dict[str, Any]) -> None:
        results.append(r)
        if r["state"] == "finished":
            scores = "  ".join(f"{c} {r['countries'][c]['overall']['balanced']:.1f}" for c in COUNTRIES)
            progress(f"[{len(results)}/{len(jobs)}] seed {r['seed']} done  {scores}  ({time.time() - t0:.0f}s)")
        else:
            progress(f"[{len(results)}/{len(jobs)}] seed {r['seed']} FAILED: {r['error']}")

    if parallel and len(jobs) > 1:
        n = workers or max(1, min(len(jobs), (os.cpu_count() or 2) - 1))
        with ProcessPoolExecutor(max_workers=n) as pool:
            for fut in as_completed([pool.submit(run_one, j) for j in jobs]):
                done(fut.result())
    else:
        for j in jobs:
            done(run_one(j))
    return sorted(results, key=lambda r: r["seed"])


def write_outputs(results: list[dict[str, Any]], out_dir: Path, static: StaticData) -> tuple[Path, Path]:
    from .report import render_report

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps(results), encoding="utf-8")
    csv_path = out_dir / "comparison.csv"
    presets = list(static.presets)
    cats = sorted({k for r in results for c in r["countries"].values() for k in c["categories"]})
    extra = [k for k in CONNECTED_METRICS if any(k in c["metrics"] for r in results for c in r["countries"].values())]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            ["seed", "country", *[f"overall_{p}" for p in presets], *[f"cat_{c}" for c in cats], *KEY_METRICS, *extra]
        )
        for r in results:
            for c, d in r["countries"].items():
                w.writerow(
                    [r["seed"], c, *[round(d["overall"][p], 4) for p in presets],
                     *[round(d["categories"].get(k, float("nan")), 4) for k in cats],
                     *[round(d["metrics"].get(k, float("nan")), 6) for k in [*KEY_METRICS, *extra]]]
                )
    html_path = out_dir / "report.html"
    html_path.write_text(render_report(results, static), encoding="utf-8")
    return csv_path, html_path


def load_results(out_dir: Path) -> list[dict[str, Any]]:
    return json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
