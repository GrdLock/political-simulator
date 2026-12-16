"""`polsim run --headless ...` (batch comparison) and `polsim report` (re-render a report from results.json)."""

from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, cast

import typer

from . import config as cfg
from .config import load_static
from .contracts.world import RunConfig

app = typer.Typer(add_completion=False, help="PolSim command line.", no_args_is_help=True)


@app.command()
def run(
    headless: Annotated[bool, typer.Option("--headless", help="Run at maximum speed and write a report.")] = False,
    years: Annotated[int, typer.Option(min=1, max=50)] = 20,
    seeds: Annotated[int, typer.Option(min=1, help="Number of seeds.")] = 5,
    seed_start: Annotated[int, typer.Option(help="First seed; seeds are start..start+N-1.")] = 1,
    sensitivity: Annotated[str, typer.Option(help="none | low | high")] = "none",
    open_mode: Annotated[bool, typer.Option("--open-mode")] = False,
    security_events: Annotated[
        bool, typer.Option("--security-events/--no-security-events", help="War, terrorism, cyberattacks and civil unrest.")
    ] = True,
    profile: Annotated[str, typer.Option(help="mock | local | plan | api")] = "mock",
    governance: Annotated[str, typer.Option(help="agents | scripted")] = "agents",
    world: Annotated[str, typer.Option(help="isolated | connected")] = "isolated",
    out: Annotated[Path | None, typer.Option(help="Output directory.")] = None,
    workers: Annotated[int | None, typer.Option(help="Parallel processes (mock/scripted only).")] = None,
) -> None:
    if not headless:
        typer.echo("Only --headless is supported here; start the UI with scripts/dev.ps1.", err=True)
        raise typer.Exit(2)
    if sensitivity not in ("none", "low", "high"):
        raise typer.BadParameter("must be none, low or high", param_hint="--sensitivity")
    if profile not in ("mock", "local", "plan", "api"):
        raise typer.BadParameter("must be mock, local, plan or api", param_hint="--profile")
    if governance not in ("agents", "scripted"):
        raise typer.BadParameter("must be agents or scripted", param_hint="--governance")
    if world not in ("isolated", "connected"):
        raise typer.BadParameter("must be isolated or connected", param_hint="--world")
    from .clock.headless import run_batch, write_outputs

    out_dir = out or (cfg.RUNS / f"headless-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
    configs = [
        RunConfig(
            seed=seed_start + i, years=years, minutes_per_year=0, open_mode=open_mode, security_events=security_events,
            governance=cast(Literal["agents", "scripted"], governance),
            world_mode=cast(Literal["isolated", "connected"], world),
            llm_profile=cast(Literal["local", "plan", "api", "mock"], profile),
            sensitivity=cast(Literal["none", "low", "high"], sensitivity), label=f"headless seed {seed_start + i}",
        )
        for i in range(seeds)
    ]
    parallel = profile == "mock" or governance == "scripted"
    typer.echo(f"{seeds} run(s) x {years} years, profile={profile}, governance={governance}, world={world}, out={out_dir}")
    results = run_batch(configs, out_dir, parallel, progress=typer.echo, workers=workers)
    csv_path, html_path = write_outputs(results, out_dir, load_static())
    typer.echo(f"Wrote {csv_path}\nWrote {html_path}")
    if not any(r["state"] == "finished" for r in results):
        raise typer.Exit(1)


@app.command("export")
def export_run(
    run: Annotated[Path, typer.Argument(help="Run folder (holds run.sqlite), or the id of a run under runs/")],
    out: Annotated[Path | None, typer.Option(help="File to write. Default: the current folder.")] = None,
) -> None:
    """Write a finished or paused run as one HTML file that opens in any browser without a server."""
    import asyncio

    from .api.export import ExportError, build_export, export_filename
    from .clock.simulation import Simulation

    folder = run if (run / "run.sqlite").exists() else cfg.RUNS / run
    if not (folder / "run.sqlite").exists():
        raise typer.BadParameter(f"no run found at {folder}", param_hint="run")

    async def go() -> Path:
        static = load_static()
        sim = await Simulation.load(folder.name, runs_dir=folder.parent, static=static)
        try:
            target = out or Path(export_filename(sim.world.run_config, folder.name))
            docs = {"methodology": (cfg.ROOT / "docs/METHODOLOGY.md").read_text(encoding="utf-8"), "constitution": static.constitution}
            return await asyncio.to_thread(build_export, sim, target, docs, lambda p, t: None)
        finally:
            await sim.close()

    try:
        path = asyncio.run(go())
    except ExportError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1) from e
    typer.echo(f"Wrote {path.resolve()} ({path.stat().st_size / 1e6:.1f} MB)")


@app.command()
def report(directory: Annotated[Path, typer.Argument(help="Directory holding results.json")]) -> None:
    """Re-render comparison.csv and report.html from a finished batch."""
    from .clock.headless import load_results, write_outputs

    csv_path, html_path = write_outputs(load_results(directory), directory, load_static())
    typer.echo(f"Wrote {csv_path}\nWrote {html_path}")
