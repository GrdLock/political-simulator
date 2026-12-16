"""Helpers shared by the golden-run test: a scripted isolated run whose metrics are frozen in golden_isolated.json."""

import asyncio
import json
import tempfile
from pathlib import Path

from polsim.clock.simulation import Simulation
from polsim.config import load_static
from polsim.contracts.common import COUNTRIES
from polsim.contracts.world import RunConfig

CONNECTED_METRICS = {
    "population_millions", "net_migration_rate", "exports_gdp", "imports_gdp", "trade_balance", "foreign_relations",
}
GOLDEN = Path(__file__).with_name("golden_isolated.json")


async def _run(world_mode: str = "isolated") -> dict:
    cfg = RunConfig(
        seed=11, years=5, minutes_per_year=0, governance="scripted", llm_profile="mock", personas_per_country=0,
        households=1000, world_mode=world_mode,  # type: ignore[arg-type]
    )
    with tempfile.TemporaryDirectory() as d:
        sim = await Simulation.create(cfg, run_id="golden", runs_dir=Path(d), static=load_static())
        try:
            await sim.run_to_end()
            assert sim.state == "finished", sim.hold_reason
            rows = sim.store.metric_rows()
            out: dict = {"metrics": {c: {} for c in COUNTRIES}, "laws": {}}
            for month, country, m in rows:
                if month % 3 == 0:
                    out["metrics"][country][str(month)] = {k: v for k, v in m.items() if k not in CONNECTED_METRICS}
            for c in COUNTRIES:
                out["laws"][c] = sorted(sim.world.countries[c].laws)
            return out
        finally:
            await sim.close()


def run_golden(world_mode: str = "isolated") -> dict:
    return asyncio.run(_run(world_mode))


if __name__ == "__main__":
    GOLDEN.write_text(json.dumps(run_golden()), encoding="utf-8")
    print("wrote", GOLDEN)
