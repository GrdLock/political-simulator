import time

import numpy as np
import pytest

from polsim.common.params import ParamSet
from polsim.config import load_static
from polsim.contracts.frame import EMPLOYED, OUT_OF_LF, UNEMPLOYED
from polsim.contracts.interfaces import PopulationSignals
from polsim.population import Population, make_name

STATIC = load_static()
BASE_M = STATIC.baseline_metrics
BASE_L = STATIC.baseline_levers
N = 10_000


@pytest.fixture(scope="module")
def pop() -> Population:
    return Population(STATIC)


@pytest.fixture(scope="module")
def params() -> ParamSet:
    return ParamSet(STATIC.parameters.values())


def signals(month: int, levers=None, metrics=None, seed: int = 7) -> PopulationSignals:
    return PopulationSignals(month=month, seed=seed, levers=dict(levers or BASE_L), metrics=dict(metrics or BASE_M))


# ---------------------------------------------------------------- generation
@pytest.mark.parametrize("seed", [1, 7, 42, 2024])
def test_generation_calibration_within_two_percent(pop, params, seed):
    f = pop.generate(seed, N)
    st = pop.step(f, signals(1, seed=seed), params)[1]
    assert st.gini == pytest.approx(0.46, rel=0.02)
    assert st.poverty_rate == pytest.approx(19.0, rel=0.02)
    assert st.median_income == pytest.approx(52000, rel=0.02)
    assert st.top_decile_share == pytest.approx(34.0, rel=0.02)


def test_generation_shares(pop):
    f = pop.generate(5, N)
    assert abs(f.insured.mean() - 0.58) < 0.005
    emp = f.employment
    in_lf = (emp != OUT_OF_LF).mean()
    assert in_lf == pytest.approx(0.625, abs=0.002)
    assert (emp == UNEMPLOYED).sum() / (emp != OUT_OF_LF).sum() == pytest.approx(0.05, abs=0.002)
    shares = np.bincount(f.lean, minlength=4) / len(f)
    assert shares == pytest.approx([0.35, 0.35, 0.12, 0.18], abs=0.02)
    assert len(f) == N and f.age.min() >= 18


def test_lean_correlates_with_demographics(pop):
    f = pop.generate(5, N)
    urban_d = (f.lean[f.urban == 2] == 1).mean()
    rural_d = (f.lean[f.urban == 0] == 1).mean()
    assert urban_d > rural_d
    old_r = (f.lean[f.age >= 60] == 0).mean()
    young_r = (f.lean[f.age < 35] == 0).mean()
    assert old_r > young_r


def test_generate_deterministic_and_seed_dependent(pop):
    a, b, c = pop.generate(3, 2000), pop.generate(3, 2000), pop.generate(4, 2000)
    assert all(np.array_equal(getattr(a, k), getattr(b, k)) for k in ("market_income", "age", "lean", "employment"))
    assert not np.array_equal(a.market_income, c.market_income)


# ---------------------------------------------------------------- step
def test_step_is_pure_and_deterministic(pop, params):
    f = pop.generate(7, 3000)
    before = f.copy()
    g1, s1 = pop.step(f, signals(1), params)
    g2, s2 = Population(STATIC).step(pop.generate(7, 3000), signals(1), params)
    assert np.array_equal(f.net_income, before.net_income) and np.array_equal(f.employment, before.employment)
    assert np.array_equal(g1.net_income, g2.net_income) and s1 == s2


def test_baseline_stationary_for_240_months(pop, params):
    f = pop.generate(7, N)
    _, s0, _ = pop.step_with_flows(f, signals(1), params)
    m = dict(BASE_M)
    for month in range(1, 241):
        m["real_wage_index"] = 100.0 * 1.016 ** (month / 12)
        f, st = pop.step(f, signals(month, metrics=m), params)
        if month % 60 == 0:
            assert st.gini == pytest.approx(0.46, rel=0.03)
            assert st.poverty_rate == pytest.approx(19.0, rel=0.06)
            assert st.top_decile_share == pytest.approx(34.0, rel=0.03)
            assert st.median_income == pytest.approx(52000 * m["real_wage_index"] / 100, rel=0.03)
    assert abs(f.insured.mean() - 0.58) < 0.005
    assert (f.employment == UNEMPLOYED).sum() / (f.employment != OUT_OF_LF).sum() == pytest.approx(0.05, abs=0.002)
    assert (f.employment != OUT_OF_LF).mean() == pytest.approx(0.625, abs=0.002)
    assert f.age.mean() == pytest.approx(50, abs=3)


def test_step_speed_10k(pop, params):
    f = pop.generate(7, N)
    f, _ = pop.step(f, signals(1), params)
    times = []
    for month in range(2, 62):
        t = time.perf_counter()
        f, _ = pop.step(f, signals(month), params)
        times.append(time.perf_counter() - t)
    assert np.median(times) < 0.004


def test_employment_targets_exact_and_minimal_moves(pop, params):
    f = pop.generate(7, N)
    f, _ = pop.step(f, signals(1), params)
    m = dict(BASE_M, unemployment=9.0)
    g, _ = pop.step(f, signals(2, metrics=m), params)
    lf = (g.employment != OUT_OF_LF).sum()
    assert (g.employment == UNEMPLOYED).sum() == int(0.09 * lf + 0.5)
    changed = (g.employment != f.employment).sum()
    assert changed < 0.05 * N  # about 4% of households move for a 4-point rise, plus ageing noise


def test_minimum_wage_lifts_low_earners(pop, params):
    f = pop.generate(7, N)
    f, base = pop.step(f, signals(1), params)
    lev = dict(BASE_L, minimum_wage=15.0)
    _, st = pop.step(f, signals(2, levers=lev), params)
    assert st.poverty_rate < base.poverty_rate


def test_redistribution_levers(pop, params):
    f = pop.generate(7, N)
    f, base = pop.step(f, signals(1), params)
    _, ubi = pop.step(f, signals(2, levers=dict(BASE_L, net_ubi=6000.0)), params)
    assert ubi.poverty_rate < base.poverty_rate and ubi.gini < base.gini
    _, tax = pop.step(f, signals(2, levers=dict(BASE_L, tax_income_high=40.0)), params)
    assert tax.top_decile_share < base.top_decile_share and tax.gini < base.gini
    _, vat = pop.step(f, signals(2, levers=dict(BASE_L, tax_sales=15.0)), params)
    assert vat.median_income < base.median_income


def test_pct_gdp_programs_scale_with_gdp(pop, params):
    f = pop.generate(7, N)
    f, _ = pop.step(f, signals(1), params)
    lev = dict(BASE_L, net_cash_welfare=2.0)
    _, s1, fl1 = pop.step_with_flows(f, signals(2, levers=lev), params)
    rich = dict(BASE_M, gdp_per_capita=BASE_M["gdp_per_capita"] * 1.5)
    _, s2, fl2 = pop.step_with_flows(f, signals(2, levers=lev, metrics=rich), params)
    assert fl2["cash_welfare"] == pytest.approx(1.5 * fl1["cash_welfare"], rel=1e-6)


def test_insurance_follows_coverage_and_wages_follow_index(pop, params):
    f = pop.generate(7, N)
    m = dict(BASE_M, coverage_rate=80.0)
    for month in range(1, 40):
        f, _ = pop.step(f, signals(month, metrics=m), params)
    assert f.insured.mean() == pytest.approx(0.80, abs=0.005)
    f2 = pop.generate(7, N)
    f2, a = pop.step(f2, signals(1), params)
    _, b = pop.step(f2, signals(2, metrics=dict(BASE_M, real_wage_index=110.0)), params)
    assert b.median_income > 1.07 * a.median_income


def test_crime_victims_follow_rates(pop, params):
    f = pop.generate(7, N)
    f, _ = pop.step(f, signals(1), params)
    lo, _ = pop.step(f, signals(2, metrics=dict(BASE_M, violent_crime=100, property_crime=500)), params)
    hi, _ = pop.step(f, signals(2, metrics=dict(BASE_M, violent_crime=800, property_crime=4000)), params)
    assert hi.crime_victim.sum() > 3 * max(lo.crime_victim.sum(), 1)


def test_sensitivity_changes_outputs(pop):
    f = pop.generate(7, 3000)
    lo = pop.step(f, signals(1), ParamSet(STATIC.parameters.values(), "low"))[1]
    hi = pop.step(f, signals(1), ParamSet(STATIC.parameters.values(), "high"))[1]
    assert lo != hi


def test_params_have_sources_and_ranges():
    for p in STATIC.parameters.values():
        if p.id.startswith("population."):
            assert p.low <= p.value <= p.high
            assert p.source.strip()


# ---------------------------------------------------------------- personas
def test_personas_stratified_and_identical_across_countries(pop):
    f = pop.generate(7, N)
    sets = {c: pop.sample_personas(f, c, 7, 80) for c in ("R", "D", "L")}
    for c, ps in sets.items():
        assert len(ps) == 80
        assert sum(p.weight for p in ps) == pytest.approx(1.0)
        assert [p.id for p in ps] == [f"{c}-cit-{i:04d}" for i in range(1, 81)]
        assert all(p.country == c for p in ps)
        assert len({p.household_id for p in ps}) == 80
    strip = lambda ps: [p.model_dump(exclude={"id", "country"}) for p in ps]  # noqa: E731
    assert strip(sets["R"]) == strip(sets["D"]) == strip(sets["L"])
    p0 = sets["R"][0]
    assert set(p0.ideology_vector) == {"market", "austerity", "tradition", "authority", "green"}
    assert all(-1 <= v <= 1 for v in p0.ideology_vector.values())
    assert 1 <= len(p0.issue_priorities) <= 5
    leans = {p.party_id for p in sets["R"]}
    assert leans == {"R", "D", "L", "I"}


def test_persona_names_match_sex_and_vary(pop):
    f = pop.generate(7, N)
    ps = pop.sample_personas(f, "R", 7, 200)
    names = {p.name for p in ps}
    assert len(names) > 150
    assert {p.demographics["sex"] for p in ps} == {"male", "female"}
    assert all(len(p.name.split()) >= 2 for p in ps)


def test_make_name():
    rng = np.random.default_rng(1)
    assert all(len(make_name(rng, "male").split()) >= 2 for _ in range(50))
    assert len({make_name(rng) for _ in range(200)}) > 150
    a = [make_name(np.random.default_rng(3), "female") for _ in range(3)]
    assert a == [make_name(np.random.default_rng(3), "female") for _ in range(3)]


def test_life_events(pop, params):
    f = pop.generate(7, 4000)
    g = f.copy()
    g.employment[:] = f.employment
    i = int(np.flatnonzero(f.employment == EMPLOYED)[0])
    g.employment[i] = UNEMPLOYED
    g.net_income = f.net_income.copy()
    g.net_income[i] = f.net_income[i] * 0.5
    ev = pop.life_events(f, g, i, 12)
    texts = " ".join(e.text for e in ev)
    assert "job" in texts.lower() and "fell" in texts
    assert all(e.month == 12 for e in ev)
    assert pop.life_events(f, f.copy(), i, 12) == []
