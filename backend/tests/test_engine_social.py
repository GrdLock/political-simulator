"""Social engine modules: direction and magnitude, baseline stability, bounds under extremes and sensitivity."""

import math
import random
import re
from pathlib import Path

import pytest

from polsim.common.params import ParamSet
from polsim.config import load_static
from polsim.contracts.interfaces import GovernanceSignals, ModuleContext
from polsim.engine.modules import crime, education, environment, freedom, health, trust, wellbeing

S = load_static()
BASE = S.baseline_metrics
MODULES = [education, health, crime, environment, freedom, trust, wellbeing]
NAMES = ["education", "health", "crime", "environment", "freedom", "trust", "wellbeing"]
OWNED = {m.id for m in S.metrics.values() if m.module in NAMES}
TREND = ("gdp_per_capita", "median_income", "real_wage_index")
G = 0.016


class Recording:
    def __init__(self, ps: ParamSet) -> None:
        self.ps, self.used = ps, set()

    def __getitem__(self, k: str) -> float:
        self.used.add(k)
        return self.ps[k]


def run(
    overrides: dict | None = None, months: int = 240, held: dict | None = None, shocks: dict | None = None,
    sens: str = "none", gov: GovernanceSignals | None = None, params=None, lever_fn=None,
) -> tuple[dict[str, float], list[dict[str, float]]]:  # fmt: skip
    levers = dict(S.baseline_levers)
    levers.update(overrides or {})
    params = params or ParamSet(S.parameters.values(), sens)  # type: ignore[arg-type]
    metrics = dict(BASE)
    latent: dict[str, float] = {}
    for m in MODULES:
        latent.update(m.init(BASE, params))
    series = []
    for month in range(1, months + 1):
        for k in TREND:
            metrics[k] = BASE[k] * math.exp(G * month / 12)
        metrics.update(held or {})
        for m in MODULES:
            ctx = ModuleContext(
                month=month, seed=1, prev=metrics, baseline=BASE, latent=latent,
                levers=lever_fn(month) if lever_fn else levers, shocks=shocks or {}, params=params,
                governance=gov or GovernanceSignals(),
            )  # fmt: skip
            r = m.step(ctx)
            assert set(r.metrics) <= OWNED
            metrics = {**metrics, **r.metrics}
            latent = {**latent, **r.latent}
        series.append(dict(metrics))
    return metrics, series


@pytest.fixture(scope="module")
def base_run() -> dict[str, float]:
    return run()[0]


def test_module_metrics_cover_ownership() -> None:
    written = set()
    ctx_metrics, _ = run(months=1)
    for k in OWNED:
        assert k in ctx_metrics
        written.add(k)
    assert written == OWNED


def test_baseline_stability(base_run: dict[str, float]) -> None:
    final, series = run()
    for k in OWNED:
        tol = 0.02 * abs(BASE[k]) + 0.5 if k != "approval" else 1.5
        if k == "health_cost_per_capita":
            assert final[k] == pytest.approx(BASE[k] * math.exp(G * 20), rel=0.01)
            continue
        for row in series:
            assert abs(row[k] - BASE[k]) <= tol, (k, row[k])


def test_approval_stays_off_extremes_under_constant_stress() -> None:
    _, series = run(held={"unemployment": 12.0, "inflation_deviation": 6.0, "inflation": 8.0})
    a = [r["approval"] for r in series]
    t = [r["trust_in_government"] for r in series]
    assert 5 < min(a) and max(a) < 60 and a[-1] > 5.01
    assert abs(a[-1] - a[-60]) < 1.0 and abs(t[-1] - t[-60]) < 1.0
    _, series = run(held={"unemployment": 3.0})
    assert max(r["approval"] for r in series) < 70


def v(overrides: dict, key: str, months: int = 120, **kw) -> float:
    return run(overrides, months, **kw)[0][key]


def b(key: str, months: int = 120, **kw) -> float:
    return run(None, months, **kw)[0][key]


def test_education() -> None:
    assert v({"edu_k12_public_funding": 3.0}, "education_quality") > b("education_quality") + 5
    # diminishing returns
    d1 = v({"edu_k12_public_funding": 1.0}, "education_quality") - b("education_quality")
    d6 = v({"edu_k12_public_funding": 6.0}, "education_quality") - b("education_quality")
    assert d1 > 0 and d6 < 6 * d1
    # school choice does nothing without K-12 funding, small with it
    assert v({"edu_school_choice": 100}, "education_quality") == pytest.approx(b("education_quality"), abs=1e-9)
    with_k = v({"edu_k12_public_funding": 3.0, "edu_school_choice": 100}, "education_quality")
    only_k = v({"edu_k12_public_funding": 3.0}, "education_quality")
    assert 0 < abs(with_k - only_k) < 2.0
    assert v({"edu_early_childhood": 1.0}, "mobility", 240) > b("mobility", 240)
    att = v({"edu_higher_ed_subsidy": 1.0, "edu_vocational": 0.4}, "education_attainment", 240)
    assert att > b("education_attainment", 240) + 2
    # slow: after 12 months only a small share of the long-run attainment change
    a12 = v({"edu_higher_ed_subsidy": 1.0}, "education_attainment", 12) - BASE["education_attainment"]
    a240 = v({"edu_higher_ed_subsidy": 1.0}, "education_attainment", 240) - BASE["education_attainment"]
    assert 0 < a12 < 0.25 * a240
    assert v({"reg_occupational_licensing": 30}, "mobility", 240) < b("mobility", 240)
    assert v({}, "mobility", 240, held={"gini": 0.56}) < b("mobility", 240) - 1.0


def test_health() -> None:
    cov0 = b("coverage_rate", 60)
    sp = {"health_model": "single_payer", "health_public_spending": 10.5}
    assert v(sp, "coverage_rate", 60) > 90
    assert v({"health_model": "single_payer", "health_public_spending": 0.0}, "coverage_rate", 60) > cov0
    assert v({"health_model": "subsidized_market", "health_public_spending": 3.5}, "coverage_rate", 60) > cov0 + 15
    assert v({"health_model": "hsa_centric", "health_public_spending": 1.5}, "coverage_rate", 60) < v(
        {"health_model": "subsidized_market", "health_public_spending": 3.5}, "coverage_rate", 60
    )
    # guaranteed issue without mandate or subsidy lowers coverage; with a mandate it raises it
    assert v({"health_preexisting_protection": True}, "coverage_rate", 60) < cov0
    assert v({"health_preexisting_protection": True, "health_insurance_mandate": True}, "coverage_rate", 60) > cov0
    # cost trade-offs
    c0 = b("health_cost_per_capita", 120)
    assert v({"health_price_controls": 80}, "health_cost_per_capita", 120) < c0
    assert v({"health_model": "hsa_centric", "health_public_spending": 1.5}, "health_cost_per_capita", 120) < c0
    assert v(sp, "health_cost_per_capita", 120) > 0.7 * c0
    assert v({"health_supply_liberalization": 80}, "health_cost_per_capita", 120) < c0
    # price controls: cheaper now, innovation drag later (relative LE falls over decades)
    le_pc_20 = v({"health_price_controls": 100}, "life_expectancy", 240) - b("life_expectancy", 240)
    le_pc_5 = v({"health_price_controls": 100}, "life_expectancy", 60) - b("life_expectancy", 60)
    assert le_pc_20 < le_pc_5 < 0.1 and le_pc_20 < 0
    # underfunded single payer worse outcomes than funded
    under = v({"health_model": "single_payer", "health_public_spending": 3.0}, "health_outcomes", 120)
    funded = v(sp, "health_outcomes", 120)
    assert under < funded
    assert v({"public_health_prevention": 1.0}, "life_expectancy", 240) > b("life_expectancy", 240) + 0.2
    assert v({}, "life_expectancy", 240, shocks={"mortality": 2.0}) == pytest.approx(
        b("life_expectancy", 240) - 2.0, abs=0.01
    )
    assert v({}, "health_cost_per_capita", 24, shocks={"health_cost": 10.0}) > b("health_cost_per_capita", 24) * 1.05
    assert v({}, "life_expectancy", 240, held={"poverty_rate": 28}) < b("life_expectancy", 240)


def test_crime() -> None:
    # police elasticity near the published -0.34 (violent)
    hi = v({"crime_police_spending": 1.2}, "violent_crime", 120)
    elas = math.log(hi / b("violent_crime", 120)) / math.log(1.2 / 0.6)
    assert -0.5 < elas < -0.2
    assert v({}, "property_crime", 60, held={"unemployment": 8.0}) > b("property_crime", 60) * 1.04
    assert v({}, "violent_crime", 60, held={"poverty_rate": 25}) > b("violent_crime", 60)
    # severity: diminishing returns, and criminogenic recidivism cost
    d_hi = b("violent_crime") - v({"crime_sentencing_severity": 100}, "violent_crime")
    d_mid = b("violent_crime") - v({"crime_sentencing_severity": 75}, "violent_crime")
    assert 0 < d_mid and d_hi < 3 * d_mid
    assert v({"crime_sentencing_severity": 100}, "recidivism") > b("recidivism")
    assert v({"crime_sentencing_severity": 100}, "incarceration_rate") > b("incarceration_rate") * 1.1
    assert v({"crime_rehabilitation": 80}, "recidivism", 120) < b("recidivism", 120) - 3
    assert v({"crime_rehabilitation": 80}, "violent_crime", 240) < b("violent_crime", 240)
    # guns: modest effect
    gun = v({"gun_restriction": 75}, "violent_crime") / b("violent_crime")
    assert 0.90 < gun < 1.0
    assert v({"drug_policy": "strict_prohibition"}, "incarceration_rate") > b("incarceration_rate") * 1.1
    assert v({"drug_policy": "decriminalized"}, "incarceration_rate") < b("incarceration_rate") * 0.95
    assert v({"drug_treatment_funding": 0.3}, "recidivism") < b("recidivism")


def test_environment() -> None:
    e0 = b("emissions", 120)
    assert v({"tax_carbon": 100}, "emissions", 120) < 0.85 * e0
    assert v({"energy_clean_subsidy": 1.0}, "emissions", 120) < 0.9 * e0
    assert v({"energy_fossil_support": 100}, "emissions", 120) > e0
    n5, n20 = v({"energy_nuclear_support": 100}, "emissions", 60), v({"energy_nuclear_support": 100}, "emissions", 240)
    assert n20 / b("emissions", 240) < n5 / b("emissions", 60) < 1.0  # builds slowly
    assert v({"env_regulation": 70}, "environmental_quality", 120) > b("environmental_quality", 120) + 4
    assert v({"env_conservation": 80}, "environmental_quality", 120) > b("environmental_quality", 120)
    assert v({}, "environmental_quality", 24, shocks={"environment": 10.0}) == pytest.approx(
        b("environmental_quality", 24) - 10.0, abs=0.01
    )
    # activity above the baseline path raises emissions
    assert v({}, "emissions", 120, held={"gdp_per_capita": 90000}) > e0


def test_freedom() -> None:
    cl0 = b("civil_liberties", 60)
    assert v({"lib_speech_protection": 100}, "civil_liberties", 60) > cl0
    assert v({"lib_speech_protection": 20}, "civil_liberties", 60) < cl0 - 8
    assert v({"lib_privacy_protection": 90}, "civil_liberties", 60) > cl0
    assert v({"gun_restriction": 90}, "civil_liberties", 60) < cl0
    assert v({"gun_restriction": 0}, "civil_liberties", 60) > cl0
    assert v({"lib_religious_exemptions": 90}, "civil_liberties", 60) > cl0
    assert v({"lib_voter_id": True}, "civil_liberties", 60) == pytest.approx(cl0, abs=0.5)
    # campaign limits are an inverted U
    assert v({"gov_campaign_finance_limits": 100}, "civil_liberties", 60) < cl0
    assert v({"drug_policy": "legal_regulated"}, "civil_liberties", 60) > cl0
    # abortion policy is excluded (D-009)
    for val in ("national_restriction", "gestational_limit", "national_protection"):
        assert v({"lib_abortion_policy": val}, "civil_liberties", 60) == pytest.approx(cl0, abs=1e-9)
        assert v({"lib_abortion_policy": val}, "economic_freedom", 60) == pytest.approx(b("economic_freedom", 60), abs=1e-9)
    ef0 = b("economic_freedom", 60)
    assert v({"tax_income_high": 60}, "economic_freedom", 60) < ef0 - 3
    assert v({"reg_business_burden": 80, "reg_occupational_licensing": 30}, "economic_freedom", 60) < ef0 - 6
    assert v({"minimum_wage": 15}, "economic_freedom", 60) < ef0
    assert v({"housing_rent_control": 80}, "economic_freedom", 60) < ef0
    assert v({"health_model": "single_payer"}, "economic_freedom", 60) < ef0 - 2
    assert v({"reg_business_burden": 0, "reg_occupational_licensing": 0}, "economic_freedom", 60) > ef0
    assert v({"monetary_framework": "dual_mandate_dovish"}, "economic_freedom", 60) < ef0


def test_trust_and_approval() -> None:
    a0, t0 = b("approval", 36), b("trust_in_government", 36)
    assert v({}, "approval", 36, held={"unemployment": 8.0}) < a0 - 5
    assert v({}, "approval", 36, held={"inflation_deviation": 4.0, "inflation": 6.0}) < a0 - 3
    assert v({}, "trust_in_government", 36, shocks={"trust": 10.0}) == pytest.approx(t0 - 10.0, abs=0.2)
    assert v({}, "trust_in_government", 36, gov=GovernanceSignals(shutdown_active=True)) < t0
    assert v({}, "approval", 36, gov=GovernanceSignals(shutdown_active=True)) < a0 - 3
    assert v({}, "approval", 36, gov=GovernanceSignals(bills_died_12m=10)) < a0
    # income growth above its reference lifts approval
    _, ser = run(held=None, months=36, lever_fn=None)
    boosted, ser2 = run(months=36, held={"median_income": BASE["median_income"] * 1.12})
    assert ser2[2]["approval"] > ser[2]["approval"]
    assert v({"gov_transparency": 100}, "trust_in_government", 120) > b("trust_in_government", 120)


def test_wellbeing() -> None:
    w0 = b("life_satisfaction", 60)
    assert v({}, "life_satisfaction", 60, held={"unemployment": 9.0}) < w0 - 0.15
    assert v({}, "life_satisfaction", 60, held={"inflation_deviation": 5.0}) < w0 - 0.1
    assert v({}, "life_satisfaction", 60, held={"housing_cost_index": 140}) < w0
    assert v({"labor_paid_leave_weeks": 12}, "life_satisfaction", 60) > w0
    assert v({"net_cash_welfare": 2.0}, "life_satisfaction", 60) > w0
    assert v({}, "life_satisfaction", 120, held={"median_income": 80000}) > b("life_satisfaction", 120)
    assert abs(v({}, "life_satisfaction", 60, held={"median_income": 80000}) - w0) < 1.0


def _levers_extreme(kind: str, rng: random.Random) -> dict:
    out: dict = {}
    for lv in S.levers.values():
        if lv.type == "continuous":
            lo, hi = float(lv.min or 0), float(lv.max or 0)
            out[lv.id] = {"min": lo, "max": hi, "rand": rng.uniform(lo, hi)}[kind]
        elif lv.type == "boolean":
            out[lv.id] = {"min": False, "max": True, "rand": rng.random() < 0.5}[kind]
        else:
            vals = list(lv.allowed_values or [])
            out[lv.id] = {"min": vals[0], "max": vals[-1], "rand": rng.choice(vals)}[kind]
    return out


@pytest.mark.parametrize("sens", ["none", "low", "high"])
@pytest.mark.parametrize("case", ["min", "max", *[f"rand{i}" for i in range(10)]])
def test_bounds_extremes(case: str, sens: str) -> None:
    rng = random.Random(case + sens)
    levers = _levers_extreme("rand" if case.startswith("rand") else case, rng)
    stress = {"demand": -5, "mortality": 3, "health_cost": 20, "trust": 20, "environment": 15, "inflation": 5}
    gov = GovernanceSignals(shutdown_active=True, laws_enacted_12m=30, bills_died_12m=40)
    for sh in (None, stress):
        final, series = run(levers, 240, shocks=sh, sens=sens, gov=gov)
        for row in series[::6] + [final]:
            for k in OWNED:
                assert not math.isnan(row[k]) and math.isfinite(row[k]), (k, case)
                d = S.metrics[k]
                assert d.plausible_min - 1e-9 <= row[k] <= d.plausible_max + 1e-9, (k, row[k], case)


def test_all_parameters_used_and_sourced() -> None:
    rec = Recording(ParamSet(S.parameters.values()))  # type: ignore[arg-type]
    cats = {lv.id: list(lv.allowed_values or []) for lv in S.levers.values() if lv.type == "categorical"}
    for lid, vals in cats.items():
        for val in vals:
            run({lid: val}, 3, params=rec)
    run({"health_model": "single_payer", "health_public_spending": 3.0}, 3, params=rec)
    run({"edu_k12_public_funding": 2.0, "edu_school_choice": 50}, 3, params=rec)
    run({}, 3, params=rec, gov=GovernanceSignals(shutdown_active=True, bills_died_12m=2, laws_enacted_12m=2))
    mine = {k for k in S.parameters if k.split(".")[0] in NAMES}
    assert mine - rec.used == set()
    for k in mine:
        assert S.parameters[k].source.strip(), k


def test_parameters_have_real_ranges() -> None:
    for k, p in S.parameters.items():
        if k.split(".")[0] in NAMES and not k.endswith("trend_growth") and p.low == p.high:
            assert p.unit in {"coverage pp", "months", "-"} or "definition" in p.source or k.endswith("term_months"), k


def test_modules_are_pure() -> None:
    src = Path(__file__).parents[1] / "polsim" / "engine" / "modules"
    for n in NAMES + ["_social"]:
        text = (src / f"{n}.py").read_text()
        assert not re.search(r"\brandom\b|np\.random|time\.time|datetime", text), n
