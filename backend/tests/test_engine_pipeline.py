"""Pipeline tests: shocks, determinism, counterfactual equivalence, stability, plausible ranges, speed."""

import math
import time

import numpy as np
import pytest

from polsim.common.levers import effective_levers
from polsim.config import load_static
from polsim.contracts import Law, LeverChange, RunConfig, Shock
from polsim.contracts.interfaces import GovernanceSignals
from polsim.engine.pipeline import Engine, shock_intensity
from polsim.population.model import Population

S = load_static()
GOV = GovernanceSignals()


def _engine(sens: str = "none", clip: bool = False) -> Engine:
    return Engine(S, Population(S), sens, clip=clip)  # type: ignore[arg-type]


def _live(eng: Engine, cfg: RunConfig, laws: list[Law], schedule: list[Shock], months: int) -> dict[str, list[float]]:
    m, lat, f = eng.init_country(cfg)
    out = {k: [v] for k, v in m.items()}
    for mo in range(1, months + 1):
        m, lat, f = eng.step(
            m, lat, f, effective_levers(S.baseline_levers, laws, mo), shock_intensity(schedule, mo), mo, cfg.seed, GOV
        )
        for k, v in m.items():
            out[k].append(v)
    return out


def _check_ranges(series: dict[str, list[float]], skip: tuple[str, ...] = ()) -> None:
    for k, vals in series.items():
        if k in skip:
            continue
        lo, hi = S.metrics[k].plausible_min, S.metrics[k].plausible_max
        arr = np.asarray(vals)
        assert np.isfinite(arr).all(), k
        assert arr.min() >= lo - 1e-9 and arr.max() <= hi + 1e-9, (k, arr.min(), arr.max(), lo, hi)


def test_shock_intensity_envelope() -> None:
    s = Shock(id="a", type="recession", name="r", start_month=10, duration_months=20, severity=1, effects={"demand": -4.0})
    assert shock_intensity([s], 9) == {} and shock_intensity([s], 30) == {}
    vals = [shock_intensity([s], m).get("demand", 0.0) for m in range(10, 30)]
    peak = int(np.argmin(vals))
    assert peak in (3, 4) and min(vals) < -3.8
    assert all(a <= b for a, b in zip(vals[peak:], vals[peak + 1 :], strict=False))
    assert vals[-1] > -0.3
    two = shock_intensity([s, s.model_copy(update={"id": "b"})], 14)
    assert two["demand"] == pytest.approx(2 * shock_intensity([s], 14)["demand"])


def test_determinism_and_country_independence() -> None:
    cfg = RunConfig(seed=3, households=1000)
    a = _live(_engine(), cfg, [], [], 24)
    b = _live(_engine(), cfg, [], [], 24)
    assert a == b


def _law(lever: str, to: float, eff: int = 6, lid: str = "L1") -> Law:
    return Law(
        id=lid, country="R", bill_id="b", title="t", enacted_month=eff - 2, effective_month=eff,
        lever_changes=[LeverChange(lever_id=lever, from_value=float(S.baseline_levers[lever]), to_value=to, phase_in_years=1)],
    )


def test_counterfactual_matches_live_run_and_exclusion_differs() -> None:
    cfg = RunConfig(seed=5, households=1500)
    laws = [_law("tax_corporate", 20.0), _law("net_ubi", 3000.0, 10, "L2")]
    sched = [Shock(id="s", type="recession", name="r", start_month=8, duration_months=12, severity=0.5, effects={"demand": -3.0, "credit": 0.4})]
    gov = [GOV] * 36
    eng = _engine()
    live = _live(eng, cfg, laws, sched, 36)
    cf = eng.counterfactual(cfg, laws, sched, gov, 36)
    assert cf.keys() == live.keys()
    for k in live:
        assert cf[k] == live[k], k
        assert len(cf[k]) == 37
    without = eng.counterfactual(cfg, laws, sched, gov, 36, exclude_law_id="L1")
    assert without["revenue"][36] < cf["revenue"][36] - 0.3
    same = eng.counterfactual(cfg, [laws[1]], sched, gov, 36)
    assert same == without


def test_speed_240_months_10k_households() -> None:
    cfg = RunConfig(seed=1, households=10_000)
    eng = _engine()
    t = time.perf_counter()
    eng.counterfactual(cfg, [], [], [], 240)
    assert time.perf_counter() - t < 5.0


def test_baseline_stays_near_baseline_for_240_months() -> None:
    """Full pipeline with the real modules and the real Population."""
    cfg = RunConfig(seed=42, households=10_000)
    s = _live(_engine(), cfg, [], [], 240)
    base = S.baseline_metrics
    g = math.exp(0.016 * 20)
    trending = ("gdp_per_capita", "real_wage_index", "median_income", "health_cost_per_capita")
    for k in trending:
        assert s[k][-1] == pytest.approx(base[k] * g, rel=0.015), k
    absolute = {"deficit": 0.6, "output_gap": 1.0, "gdp_growth": 1.0, "inflation_deviation": 0.6, "job_growth": 0.8,
                "poverty_rate": 1.3}  # household turnover moves it about +-0.9 by seed, equally in every country
    bad = []
    for k, v in s.items():
        if k in trending:
            continue
        tol = absolute.get(k)
        ok = abs(v[-1] - base[k]) <= tol if tol is not None else abs(v[-1] - base[k]) <= 0.05 * abs(base[k])
        if not ok:
            bad.append((k, base[k], round(v[-1], 3)))
    assert not bad, bad
    _check_ranges(s)


def _random_levers(rng: np.random.Generator, mode: str) -> dict:
    out = {}
    for k, lv in S.levers.items():
        if lv.type == "continuous":
            assert lv.min is not None and lv.max is not None
            if mode == "min":
                out[k] = lv.min
            elif mode == "max":
                out[k] = lv.max
            else:
                out[k] = float(rng.uniform(lv.min, lv.max))
        elif lv.type == "boolean":
            out[k] = bool(rng.integers(2)) if mode == "rand" else mode == "max"
        else:
            assert lv.allowed_values
            out[k] = str(lv.allowed_values[int(rng.integers(len(lv.allowed_values)))])
    return out


@pytest.mark.slow
@pytest.mark.parametrize("case", ["min", "max", *range(8)])
def test_extreme_and_random_mixes_stay_finite_and_plausible(case) -> None:
    rng = np.random.default_rng(100 + (case if isinstance(case, int) else 99))
    lev = _random_levers(rng, case if isinstance(case, str) else "rand")
    cfg = RunConfig(seed=11, households=2000)
    eng = _engine()
    m, lat, f = eng.init_country(cfg)
    series = {k: [v] for k, v in m.items()}
    for mo in range(1, 241):
        m, lat, f = eng.step(m, lat, f, lev, {}, mo, cfg.seed, GOV)
        for k, v in m.items():
            series[k].append(v)
    # the all-minimum corner funds less than the metric's plausible spending floor (lever minima sum to 1.3% of GDP)
    _check_ranges(series, skip=("spending", "revenue") if case == "min" else ())


@pytest.mark.parametrize("sens", ["low", "high"])
def test_sensitivity_modes_are_stable(sens: str) -> None:
    cfg = RunConfig(seed=2, households=2000)
    s = _live(_engine(sens), cfg, [], [], 240)
    _check_ranges(s)
    g = math.exp(0.016 * 20)
    assert s["gdp_per_capita"][-1] == pytest.approx(60000 * g, rel=0.05)
    assert s["debt_to_gdp"][-1] == pytest.approx(40.0, abs=8.0)
