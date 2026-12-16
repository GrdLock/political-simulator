"""PopulationModel implementation: statistical households that feel the macro outcomes and the policy levers.

The population is identical in every country: `generate` depends only on (seed, n), and `step` uses random streams that
do not contain the country id, so demographics, ages and turnover stay identical; only economic states differ.

Calibration. Money in the frame is in baseline-productivity dollars (see economy.py). `generate` calibrates the sample to
config/baseline.yaml (median net income exactly; gini, poverty and top-decile share to within a fraction of a percent) with
the constants in `generation.Calib`. The calibration is a deterministic function of (seed, n) and is cached, so households
formed during a run are drawn from the same calibrated distribution and the statistics stay at baseline.
"""

from dataclasses import replace

import numpy as np

from ..common.rng import rng_for
from ..config import StaticData
from ..contracts.common import CountryId, LeverValue
from ..contracts.frame import LEANS, HouseholdFrame
from ..contracts.interfaces import DistributionStats, ParamLookup, PopulationSignals
from ..contracts.people import Citizen, LifeEvent
from . import dynamics as dyn
from . import generation as gen
from .economy import Economy, compute_economy
from .personas import life_events as _life_events
from .personas import sample_personas as _sample_personas


class _Nominal:
    """ParamLookup over the nominal (non-sensitivity) values of the population parameters."""

    def __init__(self, static: StaticData):
        self._v = {k: float(p.value) for k, p in static.parameters.items() if k.startswith("population.")}

    def __getitem__(self, key: str) -> float:
        return self._v[key]


class _WithCalib:
    """Adds the derived `population.nonwork_scale` to a parameter lookup."""

    def __init__(self, base: ParamLookup, nonwork: float):
        self._base, self._nonwork = base, nonwork

    def __getitem__(self, key: str) -> float:
        return self._nonwork if key == "population.nonwork_scale" else self._base[key]


def arrival_rows(seed: int, month: int, n: int, arrivals_share: float) -> np.ndarray:
    """Row indices (sorted) of the households replaced by arrivals this month: a share of `arrivals_share` of the n rows
    with stochastic rounding. Pure function of (seed, month, n, share), no country id."""
    rng = rng_for(seed, "population.arrivals", month)
    u = float(rng.random())
    k = min(n, int(np.floor(arrivals_share * n + u)))
    if k <= 0:
        return np.zeros(0, dtype=np.int64)
    return np.sort(rng.choice(n, size=k, replace=False)).astype(np.int64)


def numeric_levers(levers: dict[str, LeverValue]) -> dict[str, float]:
    return {k: float(v) for k, v in levers.items() if not isinstance(v, str)}


class Population:
    def __init__(self, static: StaticData):
        self.static = static
        self._nominal = _Nominal(static)
        self._base_metrics = static.baseline_metrics
        self._base_levers = numeric_levers(static.baseline_levers)
        self._electorate = np.array([float(static.baseline["electorate"][k]) for k in LEANS])
        self._lean_b: np.ndarray | None = None
        self._calib: dict[tuple[int, int], gen.Calib] = {}
        self._pools: dict[tuple[int, int], dyn.EntrantPool] = {}

    # ------------------------------------------------------------------ helpers
    def _lean_intercepts(self) -> np.ndarray:
        """Intercepts calibrated on a fixed large reference draw; used for households formed during a run."""
        if self._lean_b is None:
            rng = rng_for(0, "population.lean_reference")
            ages = gen.draw_ages(rng, 40_000, entry=False)
            d = gen.draw_households(rng, 40_000, self._nominal, ages)
            self._lean_b, _ = gen.calibrate_lean_intercepts(d["lean_util"], self._electorate, rng)
        return self._lean_b

    def _metrics(self, signals_metrics: dict[str, float]) -> dict[str, float]:
        return {**self._base_metrics, **signals_metrics}

    def _levers(self, signals_levers: dict[str, LeverValue]) -> dict[str, float]:
        return {**self._base_levers, **numeric_levers(signals_levers)}

    def calibration(self, seed: int, n: int) -> gen.Calib:
        if (seed, n) not in self._calib:
            self.generate(seed, n)
        return self._calib[(seed, n)]

    def _pool(self, seed: int, n: int) -> dyn.EntrantPool:
        if (seed, n) not in self._pools:
            self._pools[(seed, n)] = dyn.build_entrant_pool(
                seed, self._nominal, self._lean_intercepts(), self.calibration(seed, n)
            )
        return self._pools[(seed, n)]

    # ------------------------------------------------------------------ generate
    def generate(self, seed: int, n: int) -> HouseholdFrame:
        """Identical output for every country. At baseline levers the median net income equals baseline.yaml exactly and
        gini, poverty and the top-decile share land within a fraction of a percent of it."""
        rng = rng_for(seed, "population.generate")
        nom = self._nominal
        base = self._base_metrics
        ages = gen.draw_ages(rng, n, entry=False)
        d = gen.draw_households(rng, n, nom, ages)
        _, lean = gen.calibrate_lean_intercepts(d["lean_util"], self._electorate, rng)
        slot = gen.slot_noise_cached(n)
        emp = gen.assign_employment(rng, d["age"], d["education"], d["sector"], slot, base["unemployment"], base["participation"])
        raw_w, raw_wealth = d["wage_potential"], d["wealth"]
        f = HouseholdFrame(
            market_income=np.zeros(n), net_income=np.zeros(n), wage_potential=raw_w, wealth=raw_wealth,
            health=np.zeros(n, dtype=np.float32), employment=emp, sector=d["sector"], age=d["age"], education=d["education"],
            insured=np.zeros(n, dtype=bool), region=d["region"], urban=d["urban"], size=d["size"], lean=lean,
            crime_victim=np.zeros(n, dtype=bool),
        )
        calib, econ = self._fit(f, raw_w, raw_wealth, slot)
        self._calib[(seed, n)] = calib
        f.market_income[:] = econ.market
        f.net_income[:] = econ.net
        f.insured = dyn.initial_insured(f, rng, base["coverage_rate"], econ.net, slot)
        tgt = dyn.health_target(f, np.log(np.maximum(econ.net, 1000.0) / econ.stats.median_income), nom, 0.0)
        f.health = np.clip(tgt + 0.10 * rng.standard_normal(n), 0.02, 1.0).astype(np.float32)
        self._pool(seed, n)  # build the entrant pool now so the first step is not slower than the rest
        return f

    def _fit(
        self, f: HouseholdFrame, raw_w: np.ndarray, raw_wealth: np.ndarray, slot: np.ndarray
    ) -> tuple[gen.Calib, Economy]:
        """Fit the calibration constants: scale (median), g_lo (gini), g_hi (top-decile share), nonwork (poverty).
        Leaves the calibrated wage_potential and wealth in `f`."""
        base = self._base_metrics

        def evaluate(c: gen.Calib) -> Economy:
            f.wage_potential, f.wealth = gen.apply_calib(raw_w, raw_wealth, c)
            return compute_economy(f, self._base_levers, base, _WithCalib(self._nominal, c.nonwork), slot[2])

        p_lo, p_hi = (float(x) for x in np.quantile(raw_w, (0.5, 0.9)))
        c = gen.Calib(p_lo=p_lo, p_hi=p_hi)
        best: tuple[float, gen.Calib] | None = None
        for _ in range(40):
            st = evaluate(c).stats
            c = replace(c, scale=c.scale * base["median_income"] / st.median_income)
            e_pov = base["poverty_rate"] - st.poverty_rate
            e_gini = base["gini"] - st.gini
            e_top = base["top_decile_share"] - st.top_decile_share
            err = abs(e_pov) / base["poverty_rate"] + abs(e_gini) / base["gini"] + abs(e_top) / base["top_decile_share"]
            if best is None or err < best[0]:
                best = (err, c)
            if abs(e_pov) < 0.02 and abs(e_gini) < 0.0005 and abs(e_top) < 0.05:
                break
            c = replace(
                c,
                g_hi=c.g_hi * (1.0 + float(np.clip(1.2 * e_top / base["top_decile_share"], -0.06, 0.06))),
                g_lo=c.g_lo * (1.0 + float(np.clip(1.5 * e_gini / base["gini"], -0.06, 0.06))),
                nonwork=c.nonwork * (1.0 - float(np.clip(0.05 * e_pov, -0.05, 0.05))),
            )
        assert best is not None
        c = best[1]
        st = evaluate(c).stats
        c = replace(c, scale=c.scale * base["median_income"] / st.median_income)  # exact median
        return c, evaluate(c)

    # ------------------------------------------------------------------ step
    def step(
        self, frame: HouseholdFrame, signals: PopulationSignals, params: ParamLookup
    ) -> tuple[HouseholdFrame, DistributionStats]:
        f, stats, _ = self.step_with_flows(frame, signals, params)
        return f, stats

    def step_with_flows(
        self, frame: HouseholdFrame, signals: PopulationSignals, params: ParamLookup
    ) -> tuple[HouseholdFrame, DistributionStats, dict[str, float]]:
        """Like `step`, plus mean annual $ per household (current real dollars) of each tax and transfer, which the
        fiscal module can turn into % of GDP as flow / (gdp_per_capita * mean household size)."""
        f = frame.copy()
        n = len(f)
        m = self._metrics(signals.metrics)
        lev = self._levers(signals.levers)
        seed, month = signals.seed, signals.month
        slot = gen.slot_noise_cached(n)
        calib = self.calibration(seed, n)
        p = _WithCalib(params, calib.nonwork)

        fresh = dyn.age_and_turnover(f, seed, month, self._nominal, self._pool(seed, n), m["coverage_rate"], calib)
        arrivals = m.get("net_migration_rate", 0.0) / 1000.0 / 12.0
        if arrivals > 0.0 and "imm_skill_priority" in lev:  # connected mode only; `lean` is set by population.parties
            fresh |= self._arrive(f, seed, month, arrivals, lev["imm_skill_priority"], m["coverage_rate"], p)
        noise = dyn.draw_noise(seed, month, n)
        dyn.adjust_employment(f, noise.emp, m["unemployment"], m["participation"], slot, p["population.employment_churn"])
        low_wage = m.get("ext_low_skill_wage", 0.0)
        wp_kept = f.wage_potential
        if low_wage:  # connected mode: immigration and import competition move wages of workers without a diploma
            f.wage_potential = np.where(f.education == 0, wp_kept * (1.0 + low_wage / 100.0), wp_kept)
        econ = compute_economy(f, lev, m, p, slot[2], month)
        f.wage_potential = wp_kept
        med = max(econ.stats.median_income, 1.0)
        ln_rel = np.log(np.maximum(econ.net, 1000.0) / med)
        dyn.adjust_insurance(
            f, noise.ins, m["coverage_rate"], ln_rel, slot, lev["health_public_spending"], p["population.insurance_max_move"]
        )
        dyn.update_health(f, noise.health, ln_rel, p, m["health_outcomes"] - self._base_metrics["health_outcomes"], fresh)
        dyn.draw_crime(f, noise.crime, econ.net, med, m["violent_crime"], m["property_crime"], p)
        self._update_wealth(f, econ, m, p)
        f.market_income[:] = econ.market
        f.net_income[:] = econ.net
        return f, econ.stats, econ.flows

    def _arrive(
        self, f: HouseholdFrame, seed: int, month: int, share: float, skill: float, cov_pct: float, p: ParamLookup
    ) -> np.ndarray:
        """Replace rows (chosen by `arrival_rows`) with arrivals drawn from the entrant pool by education class; the skill
        mix follows the skill-priority lever. Does not touch `lean`."""
        n = len(f)
        fresh = np.zeros(n, dtype=bool)
        rows = arrival_rows(seed, month, n, share)
        if len(rows) == 0:
            return fresh
        s = skill / 100.0
        hi = p["external.mix_hi_base"] + p["external.mix_hi_slope"] * s
        low = p["external.mix_low_base"] + p["external.mix_low_slope"] * (1.0 - s)
        mid = max(1.0 - hi - low, 0.0)
        probs = np.array([low, 0.6 * mid, 0.4 * mid, 0.7 * hi, 0.3 * hi])
        probs = probs / probs.sum()
        rng = rng_for(seed, "population.arrival_draw", month)
        cls = rng.choice(5, size=len(rows), p=probs)
        pool = self._pool(seed, n)
        edu = pool.cols["education"]
        for c in range(5):
            sel = np.flatnonzero(cls == c)
            if len(sel) == 0:
                continue
            cand = np.flatnonzero(edu == c)
            if len(cand) == 0:
                cand = np.arange(len(edu))
            take = cand[rng.integers(0, len(cand), size=len(sel))]
            r = rows[sel]
            for name in ("age", "education", "region", "urban", "size", "sector", "wage_potential", "wealth"):
                getattr(f, name)[r] = pool.cols[name][take]
            f.employment[r] = 0
            f.insured[r] = pool.u_ins[take] < cov_pct / 100.0
        f.wage_potential[rows] *= p["external.arrival_wage_factor"]
        f.wealth[rows] *= p["external.arrival_wealth_factor"]
        fresh[rows] = True
        return fresh

    def _update_wealth(self, f: HouseholdFrame, econ: Economy, m: dict[str, float], p: ParamLookup) -> None:
        """Wealth accumulates slowly: a fraction of any gain in net income over what the baseline tax would leave is saved,
        and a wealth tax is partly paid out of the stock. Life-cycle growth happens at birthdays."""
        g = m["real_wage_index"] / 100.0
        ref = econ.market * (1.0 - self._base_levers["tax_income_mid"] / 100.0)
        d_w = p["population.saving_propensity"] * (econ.net - ref) / 12.0
        if econ.wealth_tax is not None:
            d_w = d_w - p["population.wealth_tax_from_stock"] * econ.wealth_tax / 12.0
        f.wealth = np.maximum(f.wealth + d_w / g, 0.0)

    # ------------------------------------------------------------------ personas
    def sample_personas(self, frame: HouseholdFrame, country: CountryId, seed: int, n: int) -> list[Citizen]:
        return _sample_personas(frame, country, seed, n, self.static)

    def life_events(
        self, before: HouseholdFrame, after: HouseholdFrame, household_id: int, month: int
    ) -> list[LifeEvent]:
        return _life_events(before, after, household_id, month)
