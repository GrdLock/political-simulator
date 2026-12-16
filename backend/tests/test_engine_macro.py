"""Direction and magnitude tests for the macro-side modules (macro, labor, prices, fiscal) and engine.budget."""

import math
import re
from functools import cache
from pathlib import Path

import pytest

from polsim.common.params import ParamSet
from polsim.config import load_static
from polsim.contracts import RunConfig, Shock
from polsim.contracts.interfaces import GovernanceSignals
from polsim.engine.budget import estimate_budget_impact
from polsim.engine.pipeline import Engine, shock_intensity
from polsim.population.model import Population

S = load_static()
CFG = RunConfig(seed=7, households=2000)
GOV = GovernanceSignals()


@cache
def _engine() -> Engine:
    return Engine(S, Population(S), clip=False)


def run(changes: dict | None = None, months: int = 60, shocks: list[Shock] | None = None, start: dict | None = None):
    """Run from baseline with constant lever overrides; returns (final metrics, final latent, [metrics per month])."""
    eng = _engine()
    m, lat, f = eng.init_country(CFG)
    m.update(start or {})
    lev = {**S.baseline_levers, **(changes or {})}
    hist = []
    for mo in range(1, months + 1):
        m, lat, f = eng.step(m, lat, f, lev, shock_intensity(shocks or [], mo), mo, CFG.seed, GOV)
        hist.append(m)
    return m, lat, hist


@cache
def base_run(months: int):
    return run(months=months)


def test_every_parameter_has_a_source_and_range() -> None:
    mine = {k: v for k, v in S.parameters.items() if k.split(".")[0] in {"macro", "labor", "prices", "fiscal", "pipeline"}}
    assert len(mine) > 150
    for k, p in mine.items():
        assert p.source.strip(), k
        assert p.low <= p.value <= p.high, k


def test_parameters_referenced_exist() -> None:
    names = set()
    for f in Path(__file__).parents[1].glob("polsim/engine/**/*.py"):
        names |= set(re.findall(r'"((?:macro|labor|prices|fiscal|pipeline)\.[a-z_0-9]+)"', f.read_text()))
    latent = {n for n in names if n not in S.parameters}
    # everything not a parameter must be a latent stock written by a module
    _, lat, _ = base_run(1)
    assert latent <= {k.rstrip("0123456789") for k in lat} | set(lat), latent - set(lat)


def test_baseline_calibration_month_one() -> None:
    m, _, _ = base_run(1)
    assert m["revenue"] == pytest.approx(5.36, abs=0.05)
    assert m["spending"] == pytest.approx(6.8, abs=0.05)
    assert m["deficit"] == pytest.approx(1.44, abs=0.06)
    assert m["gdp_per_capita"] == pytest.approx(60000 * math.exp(0.016 / 12), rel=0.01)


def test_higher_corporate_tax_raises_revenue_and_lowers_capital() -> None:
    b, bl_, _ = base_run(120)
    m, lat, _ = run({"tax_corporate": 25.0}, 120)
    m1, _, _ = run({"tax_corporate": 25.0}, 6)
    assert m1["revenue"] > base_run(6)[0]["revenue"] + 0.5
    assert lat["macro.log_ky"] < bl_["macro.log_ky"] - 0.02
    assert m["gdp_per_capita"] < b["gdp_per_capita"]


def test_corporate_laffer_peak_between_30_and_55() -> None:
    p = ParamSet(S.parameters.values())
    base = S.baseline_levers
    cost = {c: estimate_budget_impact(S, base, {**base, "tax_corporate": c}, S.baseline_metrics) for c in (10, 40, 50)}
    assert cost[40] < cost[10] and cost[50] > cost[40]
    assert p["fiscal.eps_corp"] > 0


def test_top_income_rate_laffer_peak_near_70() -> None:
    base = S.baseline_levers
    d = {r: estimate_budget_impact(S, base, {**base, "tax_income_high": r}, S.baseline_metrics) for r in (50, 70, 90)}
    assert d[70] < d[50] and d[90] > d[70]


def test_minimum_wage_small_effect_at_12_large_at_30() -> None:
    b, _, _ = base_run(60)
    u12 = run({"minimum_wage": 12.0}, 60)[0]["unemployment"] - b["unemployment"]
    u30 = run({"minimum_wage": 30.0}, 60)[0]["unemployment"] - b["unemployment"]
    assert 0.0 <= u12 < 0.6
    assert u30 > 3.0 and u30 > 8 * u12


def test_looser_zoning_lowers_housing_cost_over_years() -> None:
    _, _, h = run({"housing_zoning_restriction": 10.0}, 120)
    _, _, hb = base_run(120)
    r = [h[i]["housing_cost_index"] / hb[i]["housing_cost_index"] for i in (11, 59, 119)]
    assert r[0] > r[1] > r[2]
    assert r[2] < 0.92


def test_rent_control_helps_short_run_hurts_long_run() -> None:
    _, _, h = run({"housing_rent_control": 80.0}, 180)
    _, _, hb = base_run(180)
    assert h[11]["housing_cost_index"] < hb[11]["housing_cost_index"]
    assert h[179]["housing_cost_index"] > h[11]["housing_cost_index"] / hb[11]["housing_cost_index"] * hb[179]["housing_cost_index"]


def test_high_debt_raises_bond_rate_and_drags_output() -> None:
    m, lat, hist = run(months=18, start={"debt_to_gdp": 190.0})
    b = base_run(18)[0]
    assert m["bond_rate"] > b["bond_rate"] + 3.0
    assert lat["fiscal.crisis"] > 0.5
    assert min(h["output_gap"] for h in hist) < -1.5


def test_debt_stress_is_smooth_not_a_cliff() -> None:
    rates = [run(months=24, start={"debt_to_gdp": d})[0]["bond_rate"] for d in (60, 90, 120, 150, 180)]
    assert all(b > a for a, b in zip(rates, rates[1:], strict=False))
    assert max(b - a for a, b in zip(rates, rates[1:], strict=False)) < 5.0


def test_debt_identity_holds_every_month() -> None:
    _, lat, hist = run({"net_ubi": 4000.0, "tax_corporate": 10.0}, 36)
    prev_debt = S.baseline_metrics["debt_to_gdp"]
    for m in hist:
        step = (m["deficit"] + lat["fiscal.sfa"] - (m["gdp_growth"] + m["inflation"]) / 100.0 * prev_debt) / 12.0
        assert m["debt_to_gdp"] - prev_debt == pytest.approx(step, abs=1e-9)
        prev_debt = m["debt_to_gdp"]


def test_balanced_budget_rule_trims_deficit() -> None:
    free = run({"net_ubi": 6000.0}, 72)[0]
    ruled = run({"net_ubi": 6000.0, "gov_balanced_budget_rule": True}, 72)[0]
    assert free["deficit"] > 5.0
    assert ruled["deficit"] < 1.0
    assert ruled["debt_to_gdp"] < free["debt_to_gdp"]


def test_balanced_budget_rule_has_output_cost() -> None:
    _, _, free = run({"net_ubi": 6000.0}, 24)
    _, _, ruled = run({"net_ubi": 6000.0, "gov_balanced_budget_rule": True}, 24)
    assert min(h["output_gap"] for h in ruled) < min(h["output_gap"] for h in free)


def test_budget_impact_dollar_programs_scale_with_gdp() -> None:
    base = S.baseline_levers
    ubi = estimate_budget_impact(S, base, {**base, "net_ubi": 6000.0}, S.baseline_metrics)
    assert ubi == pytest.approx(100 * 6000 * 0.78 / 60000, rel=0.02)
    rich = estimate_budget_impact(S, base, {**base, "net_ubi": 6000.0}, {**S.baseline_metrics, "gdp_per_capita": 90000.0})
    assert rich < ubi * 0.7
    assert estimate_budget_impact(S, base, base, S.baseline_metrics) == 0.0
    assert estimate_budget_impact(S, base, {**base, "tax_corporate": 20.0}, S.baseline_metrics) < -0.3


def test_education_funding_raises_tfp_after_lag() -> None:
    _, _, h = run({"spend_rnd": 2.0}, 120)
    _, _, hb = base_run(120)
    assert h[119]["tfp_index"] > hb[119]["tfp_index"] * 1.01
    assert h[5]["tfp_index"] / hb[5]["tfp_index"] < h[119]["tfp_index"] / hb[119]["tfp_index"]


def test_heavy_regulation_lowers_tfp_and_business_formation() -> None:
    _, _, h = run({"reg_business_burden": 90.0}, 96)
    _, _, hb = base_run(96)
    assert h[95]["tfp_index"] < hb[95]["tfp_index"] * 0.95
    assert h[95]["business_formation"] < hb[95]["business_formation"] * 0.85


def test_framework_changes_output_stabilization() -> None:
    shock = [Shock(id="s", type="recession", name="r", start_month=12, duration_months=24, severity=0.8, effects={"demand": -5.0})]
    gaps = {}
    for fw in ("taylor_independent", "commodity_standard"):
        _, _, h = run({"monetary_framework": fw}, 60, shock)
        gaps[fw] = min(x["output_gap"] for x in h)
    assert gaps["commodity_standard"] < gaps["taylor_independent"] - 0.5


def test_inflation_target_lever_moves_inflation() -> None:
    m = run({"monetary_inflation_target": 5.0}, 120)[0]
    assert m["inflation"] > 3.5 and m["inflation_deviation"] > 1.5


def test_recession_shock_raises_unemployment_and_deficit() -> None:
    shock = [Shock(id="s", type="recession", name="r", start_month=6, duration_months=24, severity=0.8, effects={"demand": -5.0})]
    _, _, h = run(months=36, shocks=shock)
    _, _, hb = base_run(36)
    assert max(x["unemployment"] for x in h) > max(x["unemployment"] for x in hb) + 0.5
    assert max(x["deficit"] for x in h) > max(x["deficit"] for x in hb)


def test_ubi_lowers_participation_and_eitc_raises_it() -> None:
    b = base_run(36)[0]["participation"]
    assert run({"net_ubi": 6000.0}, 36)[0]["participation"] < b - 0.4
    assert run({"net_eitc": 1.5}, 36)[0]["participation"] > b + 0.2


def test_balanced_budget_rule_protects_police_and_courts() -> None:
    from polsim.engine.modules.fiscal import CORE_LEVERS, apply_service_cut

    levers = {**S.baseline_levers, "net_cash_welfare": 4.0, "net_ubi": 6000.0, "gov_balanced_budget_rule": True}
    _, latent, _ = run({k: levers[k] for k in ("net_cash_welfare", "net_ubi", "gov_balanced_budget_rule")}, 72)
    assert latent["fiscal.cut"] > 0.4
    seen = apply_service_cut(levers, latent)
    for k in CORE_LEVERS:
        assert float(seen[k]) >= 0.69 * float(levers[k])
    assert float(seen["net_cash_welfare"]) < (1 - latent["fiscal.cut"]) * 4.0  # carries more than an equal share
