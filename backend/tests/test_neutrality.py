"""Section 11 guardrails: the comparison is fair by construction."""

import inspect

from polsim.config import load_static
from polsim.contracts import COUNTRIES, RunConfig
from polsim.engine.pipeline import Engine
from polsim.governance.scripted import ScriptedGovernance
from polsim.population.model import Population
from polsim.shocks.schedule import build_schedule

S = load_static()


def test_engine_never_receives_a_country() -> None:
    """The engine cannot favor a country it is never told about."""
    for fn in (Engine.init_country, Engine.step, Engine.counterfactual):
        assert not {"country", "party", "c"} & set(inspect.signature(fn).parameters)


def test_shocks_and_start_are_shared() -> None:
    assert build_schedule(5, 20) == build_schedule(5, 20)
    e = Engine(S, Population(S))
    a, b = e.init_country(RunConfig(seed=5, households=500)), e.init_country(RunConfig(seed=5, households=500))
    assert a[0] == b[0] and a[1] == b[1] and (a[2].net_income == b[2].net_income).all()


async def test_swapping_support_swaps_outcomes(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Same laws in two differently labelled countries give bit-identical metrics."""
    from polsim.clock.simulation import Simulation

    class SameLaws(ScriptedGovernance):
        async def run_month(self, ctx, country):  # type: ignore[no-untyped-def]
            if country == "R":
                await super().run_month(ctx, country)
            else:  # copy R's laws under this country's label
                ctx.country(country).laws = dict(ctx.country("R").laws)

    cfg = RunConfig(seed=9, years=3, minutes_per_year=0, governance="scripted", llm_profile="mock", households=500, personas_per_country=0)
    sim = await Simulation.create(cfg, run_id="neutral", runs_dir=tmp_path, static=S)
    sim.governance = SameLaws()
    try:
        await sim.run_to_end()
        assert sim.state == "finished", sim.hold_reason
        assert sim.world.countries["R"].laws
        base = sim.world.countries["R"].metrics
        for c in COUNTRIES:
            assert sim.world.countries[c].metrics == base
    finally:
        await sim.close()
