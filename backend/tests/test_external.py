"""Connected world mode: golden isolated equality, stationarity, trade, migration, symmetry, stability, restart."""

import json
import math
from pathlib import Path

import numpy as np
import pytest
from golden_support import GOLDEN, run_golden

from polsim.clock.simulation import Simulation
from polsim.common.params import ParamSet
from polsim.config import load_static
from polsim.contracts import RunConfig
from polsim.contracts.common import COUNTRIES
from polsim.contracts.interfaces import CountryEconomy, GovernanceSignals
from polsim.engine.external import ExternalModel, merge_channels
from polsim.engine.pipeline import Engine, shock_intensity
from polsim.population.model import Population
from polsim.shocks.schedule import build_schedule

S = load_static()
GOV = GovernanceSignals()


def test_isolated_matches_golden_exactly() -> None:
    got = run_golden("isolated")
    want = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert got == want


def _ext() -> ExternalModel:
    return ExternalModel(S, ParamSet(S.parameters.values(), "none"))  # type: ignore[arg-type]


def _econ(levers: dict[str, dict] | None = None, metrics: dict[str, dict] | None = None) -> dict:
    out = {}
    for c in COUNTRIES:
        lv = dict(S.baseline_levers)
        lv.update((levers or {}).get(c, {}))
        out[c] = CountryEconomy({**S.baseline_metrics, **(metrics or {}).get(c, {})}, {}, lv)
    return out


def _trend(m: int) -> dict:
    g = math.exp(0.016 * (m - 1) / 12)
    b = S.baseline_metrics
    return {k: b[k] * g for k in ("gdp_per_capita", "median_income")}


def _run_ext(months: int, levers=None, schedule=None, feed_metrics=True, seed=3):
    """Drive the external model alone, feeding back population and trending income; returns per-month outputs."""
    ext = _ext()
    st = ext.init(RunConfig())
    hist = []
    mets = {c: dict(S.baseline_metrics) for c in COUNTRIES}
    for m in range(1, months + 1):
        econ = {c: CountryEconomy({**mets[c], **_trend(m)}, {}, {**S.baseline_levers, **(levers or {}).get(c, {})}) for c in COUNTRIES}
        st, ch, mt = ext.step(st, econ, schedule or [], m, seed)
        if feed_metrics:
            for c in COUNTRIES:
                mets[c].update(mt[c])
        hist.append((st, ch, mt))
    return hist


def test_baseline_is_stationary_without_noise_effects() -> None:
    # pin the world cycle off by using zero sd: parameters from a custom ParamSet
    ext = _ext()
    ext.p = _Zero(ext.p)
    st = ext.init(RunConfig())
    for m in range(1, 241):
        econ = {c: CountryEconomy({**S.baseline_metrics, **_trend(m)}, {}, dict(S.baseline_levers)) for c in COUNTRIES}
        st, ch, mt = ext.step(st, econ, [], m, 1)
        for c in COUNTRIES:
            assert ch[c] == {}
            assert mt[c]["exports_gdp"] == pytest.approx(12.0) and mt[c]["imports_gdp"] == pytest.approx(12.0)
            assert abs(mt[c]["net_migration_rate"]) < 1e-9 and mt[c]["population_millions"] == pytest.approx(100.0)
            assert mt[c]["foreign_relations"] == pytest.approx(20.0)


class _Zero:
    def __init__(self, base):
        self.base = base

    def __getitem__(self, k: str) -> float:
        return 0.0 if k in ("external.w_gap_sd", "external.w_price_sd") else self.base[k]


def test_tariff_increase_raises_revenue_and_prices_lowers_trade_and_draws_retaliation() -> None:
    base = _run_ext(48)
    hike = _run_ext(48, levers={"R": {"trade_tariff": 20.0}})
    st, ch, mt = hike[-1]
    bst, bch, bmt = base[-1]
    assert ch["R"]["ext_revenue"] > 0.3
    assert mt["R"]["imports_gdp"] < bmt["R"]["imports_gdp"] - 1.0
    assert mt["R"]["exports_gdp"] < bmt["R"]["exports_gdp"]  # retaliation and the real exchange rate
    assert sum(h[1]["R"].get("inflation", 0.0) for h in hike[:30]) > 0.0
    assert st.latent["ret.D>R"] > 5.0 and st.latent["ret.W>R"] > 5.0
    assert ch["R"].get("tfp", 0.0) < -0.3
    assert mt["D"]["exports_gdp"] < bmt["D"]["exports_gdp"]  # partners lose R's market
    assert st.relations["D-R"] < bst.relations["D-R"] - 0.1
    assert abs(mt["R"]["trade_balance"]) < 3.0


def test_openness_effects() -> None:
    open_ = _run_ext(60, levers={"R": {"trade_agreements": 100.0, "trade_tariff": 0.0}})
    closed = _run_ext(60, levers={"R": {"trade_agreements": 0.0, "trade_domestic_preference": 80.0}})
    base = _run_ext(60)
    assert open_[-1][1]["R"]["tfp"] > base[-1][1].get("R", {}).get("tfp", 0.0) + 0.3
    assert closed[-1][1]["R"]["tfp"] < -0.3
    assert open_[-1][2]["R"]["imports_gdp"] > base[-1][2]["R"]["imports_gdp"]
    assert closed[-1][2]["R"]["imports_gdp"] < base[-1][2]["R"]["imports_gdp"]


def test_migration_conserves_people_and_responds_to_gaps() -> None:
    hist = _run_ext(36)
    for st, _, _ in hist:
        net = {n: 0.0 for n in ("R", "D", "L", "W")}
        for f in st.flows:
            net[f.target] += f.migrants
            net[f.source] -= f.migrants
        assert sum(net.values()) == pytest.approx(0.0, abs=1e-9)
    # richer, safer, freer country R draws people; a poor one loses them
    ext = _ext()
    st = ext.init(RunConfig())
    econ = _econ(metrics={"R": {"median_income": 70000.0, "unemployment": 3.0, "life_satisfaction": 7.2, "civil_liberties": 85.0}})
    for _ in range(24):
        st, _, mt = ext.step(st, econ, [], 1, 1)
    assert mt["R"]["net_migration_rate"] > 0 > mt["D"]["net_migration_rate"]
    assert abs(mt["R"]["net_migration_rate"]) < 15
    # admissions cap, enforcement leakage
    capped = _econ(levers={"R": {"imm_admissions": 0.05}}, metrics={"R": {"median_income": 70000.0}})
    free = _econ(levers={"R": {"imm_admissions": 2.0, "imm_border_enforcement": 0.0}}, metrics={"R": {"median_income": 70000.0}})
    outs = []
    for econ2 in (capped, free):
        st = ext.init(RunConfig())
        for _ in range(24):
            st, _, mt = ext.step(st, econ2, [], 1, 1)
        outs.append(mt["R"]["net_migration_rate"])
    assert outs[0] < outs[1]
    # more enforcement means less inflow, at a cost
    hi = _econ(levers={"R": {"imm_border_enforcement": 100.0}})
    lo = _econ(levers={"R": {"imm_border_enforcement": 0.0}})
    res = []
    for e in (hi, lo):
        st = ext.init(RunConfig())
        st, ch, mt = ext.step(st, e, [], 1, 1)
        res.append((mt["R"]["net_migration_rate"], ch["R"].get("ext_spending", 0.0)))
    assert res[0][0] < res[1][0] and res[0][1] > res[1][1]


def test_label_symmetry_is_exact() -> None:
    ext = _ext()
    lv_a = {"R": {"trade_tariff": 25.0, "imm_admissions": 1.0}, "D": {"trade_agreements": 80.0}, "L": {"fp_foreign_aid": 0.5}}
    perm = {"R": "L", "D": "R", "L": "D"}
    lv_b = {perm[c]: v for c, v in lv_a.items()}
    runs = []
    for lv in (lv_a, lv_b):
        st = ext.init(RunConfig())
        mets = {c: dict(S.baseline_metrics) for c in COUNTRIES}
        out = []
        for m in range(1, 61):
            econ = {c: CountryEconomy({**mets[c], **_trend(m)}, {}, {**S.baseline_levers, **lv.get(c, {})}) for c in COUNTRIES}
            st, ch, mt = ext.step(st, econ, [], m, 5)
            for c in COUNTRIES:
                mets[c].update(mt[c])
            out.append((ch, mt))
        runs.append(out)
    for (ch_a, mt_a), (ch_b, mt_b) in zip(*runs, strict=True):
        for c in COUNTRIES:
            assert ch_a[c] == ch_b[perm[c]] and mt_a[c] == mt_b[perm[c]]


def _engine(clip: bool) -> Engine:
    return Engine(S, Population(S), "none", clip=clip)  # type: ignore[arg-type]


def _world_run(eng: Engine, cfg: RunConfig, lever_fn, months: int, schedule=None):
    ext = ExternalModel(S, eng.params)
    st = ext.init(cfg)
    init = {c: eng.init_country(cfg) for c in COUNTRIES}
    mets = {c: init[c][0] for c in COUNTRIES}
    lat = {c: init[c][1] for c in COUNTRIES}
    fr = {c: init[c][2] for c in COUNTRIES}
    series = {c: {k: [v] for k, v in mets[c].items()} for c in COUNTRIES}
    for m in range(1, months + 1):
        lev = {c: lever_fn(c, m) for c in COUNTRIES}
        sh = shock_intensity(schedule or [], m)
        st, ch, em = ext.step(st, {c: CountryEconomy(mets[c], lat[c], lev[c]) for c in COUNTRIES}, schedule or [], m, cfg.seed)
        for c in COUNTRIES:
            mets[c], lat[c], fr[c] = eng.step({**mets[c], **em[c]}, lat[c], fr[c], lev[c], merge_channels(sh, ch[c]), m, cfg.seed, GOV)
            for k, v in mets[c].items():
                series[c][k].append(v)
    return series


@pytest.mark.slow
@pytest.mark.parametrize("mode", ["min", "max", "random"])
def test_no_explosion_at_extreme_levers_240_months(mode: str) -> None:
    rng = np.random.default_rng(9)
    pick = {}
    for k, lv in S.levers.items():
        if lv.type == "continuous":
            assert lv.min is not None and lv.max is not None
            pick[k] = lv.min if mode == "min" else lv.max if mode == "max" else float(rng.uniform(lv.min, lv.max))
        elif lv.type == "boolean":
            pick[k] = mode == "max" or (mode == "random" and bool(rng.random() < 0.5))
        else:
            pick[k] = lv.allowed_values[0] if mode == "min" else lv.allowed_values[-1] if mode == "max" else lv.allowed_values[int(rng.integers(len(lv.allowed_values)))]  # type: ignore[index]
    cfg = RunConfig(seed=4, households=1000, world_mode="connected")
    sched = build_schedule(4, 20, "connected")
    # one country at the extremes, the other two at baseline
    ser = _world_run(_engine(False), cfg, lambda c, m: dict(pick) if c == "R" else dict(S.baseline_levers), 240, sched)
    for c in COUNTRIES:
        for k in ("exports_gdp", "imports_gdp", "trade_balance", "net_migration_rate", "population_millions", "foreign_relations"):
            a = np.asarray(ser[c][k])
            assert np.isfinite(a).all(), (c, k)
            assert a.min() >= S.metrics[k].plausible_min and a.max() <= S.metrics[k].plausible_max, (c, k, a.min(), a.max())
        assert max(abs(v) for v in ser[c]["trade_balance"]) < 15


def _small_cfg(years: int = 1, **kw) -> RunConfig:
    return RunConfig(seed=11, years=years, minutes_per_year=0, governance="scripted", llm_profile="mock",
                     personas_per_country=0, households=1000, world_mode="connected", **kw)


async def _sim(tmp: Path, run_id: str, years: int = 1) -> Simulation:
    return await Simulation.create(_small_cfg(years), run_id=run_id, runs_dir=tmp, static=load_static())


def _core(sim: Simulation) -> dict:
    d = sim.world.model_dump(mode="json")
    d.pop("run_id")
    d.pop("last_event_id")
    return d


async def test_pause_resume_restart_equal_uninterrupted_in_connected_mode(tmp_path) -> None:
    ref = await _sim(tmp_path / "a", "ref")
    await ref.run_to_end()
    ref_world, ref_rows = _core(ref), ref.store.metric_rows()
    assert ref.world.external is not None and ref_world
    await ref.close()
    for restart in (False, True):
        d = tmp_path / ("r" if restart else "p")
        sim = await _sim(d, "x")
        sim.listeners.append(lambda evs, s=sim: s.request_pause() if any(e.type == "clock.month" and e.month == 5 for e in evs) else None)
        await sim.resume()
        await sim.wait_idle()
        assert sim.world.month == 5
        if restart:
            await sim.close()
            sim = await Simulation.load("x", runs_dir=d, static=load_static())
        sim.listeners.clear()
        await sim.run_to_end()
        assert _core(sim) == ref_world
        assert sim.store.metric_rows() == ref_rows
        await sim.close()


async def test_joint_counterfactual_is_exact(tmp_path) -> None:
    sim = await _sim(tmp_path, "cf", years=2)
    await sim.run_to_end()
    w = sim.world
    through = w.month
    laws = {c: list(w.countries[c].laws.values()) for c in COUNTRIES}
    sig = {c: list(sim.signals[c][:through]) for c in COUNTRIES}
    series = sim.engine.counterfactual_world(w.run_config, laws, w.shock_schedule, sig, through, None)
    rows = sim.store.metric_rows()
    for c in COUNTRIES:
        live = [m for month, country, m in rows if country == c]
        assert len(live) == through + 1
        for k in ("gdp_per_capita", "unemployment", "debt_to_gdp", "exports_gdp", "population_millions", "net_migration_rate"):
            assert series[c][k] == [m[k] for m in live], (c, k)
    some = next(c for c in COUNTRIES if laws[c])
    without = sim.engine.counterfactual_world(w.run_config, laws, w.shock_schedule, sig, through, (some, laws[some][0].id))
    assert any(without[some][k] != series[some][k] for k in series[some])
    await sim.close()


def test_world_events_do_not_change_existing_shocks() -> None:
    iso = build_schedule(5, 20)
    con = build_schedule(5, 20, "connected")
    assert [s for s in con if not s.id.startswith("world-")] == iso
    kinds = {s.type for s in con} - {s.type for s in iso}
    assert kinds <= {"global_slump", "energy_price_spike", "foreign_conflict", "refugee_crisis"} and kinds


def test_catalog_connected_entries() -> None:
    ent = [e for e in S.catalog.values() if e.domain in ("trade", "immigration", "foreign_policy")]
    assert len(ent) >= 22
    assert not any(e.domain in ("trade", "immigration", "foreign_policy") for e in S.for_mode("isolated").catalog.values())
    assert all(len(e.faction_support) == 10 and e.support_sources for e in ent)
