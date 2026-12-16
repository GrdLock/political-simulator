"""Monthly household dynamics: ageing and turnover, employment moves, insurance, health, crime exposure.

Random numbers: two streams per month, neither containing the country id. `population.turnover` drives ageing and the
formation of replacement households (identical in every country); `population.noise` supplies fixed-size arrays for the
other processes, always drawn in full, so countries share random numbers wherever their inputs match.
"""

from dataclasses import dataclass

import numpy as np

from ..common.rng import rng_for
from ..contracts.frame import EMPLOYED, OUT_OF_LF, UNEMPLOYED, HouseholdFrame
from ..contracts.interfaces import ParamLookup
from .generation import (
    Calib,
    adults_children,
    apply_calib,
    dissolution_hazard,
    draw_ages,
    draw_households,
    draw_lean,
    edu_upgrade_prob,
    experience_profile,
    growth_exponent,
    gumbel_from_exp,
    household_log_earnings_shift,
    layoff_score,
    lf_score,
    size_band,
    size_from_uniform,
    wealth_growth,
)


@dataclass
class Noise:
    """Fixed-size noise for one month. emp and ins are standard exponentials E: -log(E) is a standard Gumbel."""

    emp: np.ndarray
    ins: np.ndarray
    health: np.ndarray
    crime: np.ndarray


def draw_noise(seed: int, month: int, n: int) -> Noise:
    rng = rng_for(seed, "population.noise", month)
    return Noise(
        emp=rng.standard_exponential(n), ins=rng.standard_exponential(n), health=rng.standard_normal(n), crime=rng.random(n)
    )


def _top(rows: np.ndarray, score: np.ndarray, k: int) -> np.ndarray:
    """The k entries of `rows` with the highest `score` (score is aligned with rows)."""
    if k >= len(rows):
        return rows
    if k <= 0:
        return rows[:0]
    return rows[np.argpartition(-score, k - 1)[:k]]


# --------------------------------------------------------------------------- ageing and turnover
ENTRANTS_PER_MONTH = 32


@dataclass
class EntrantPool:
    """Newly formed households for the whole run, drawn once per (seed, n) from the calibrated distribution: month m
    takes rows [(m-1) * 32, ...). Pure function of (seed, n), so every country receives the same entrants."""

    cols: dict[str, np.ndarray]
    lean: np.ndarray
    u_ins: np.ndarray

    def take(self, month: int, k: int) -> np.ndarray:
        size = len(self.lean)
        return (np.arange(k) + (month - 1) * ENTRANTS_PER_MONTH) % size


def build_entrant_pool(seed: int, nominal: ParamLookup, lean_b: np.ndarray, calib: Calib, months: int = 600) -> EntrantPool:
    rng = rng_for(seed, "population.entrant_pool")
    m = months * ENTRANTS_PER_MONTH
    ages = draw_ages(rng, m, entry=True)
    d = draw_households(rng, m, nominal, ages)
    d["wage_potential"], d["wealth"] = apply_calib(d["wage_potential"], d["wealth"], calib)
    return EntrantPool(cols=d, lean=draw_lean(rng, d["lean_util"], lean_b), u_ins=rng.random(m))


def _life_cycle_updates(
    f: HouseholdFrame, idx: np.ndarray, old: np.ndarray, new: np.ndarray, u_edu: np.ndarray, u_size: np.ndarray,
    p: ParamLookup, calib: Calib,
) -> None:
    """Degrees released at 22 and 25 and household size redrawn when the head moves to a new age band, so that the
    cross-section by age keeps the generated shape as cohorts age. Earnings and wealth are re-levelled to match."""
    edu_old = f.education[idx].copy()
    size_old = f.size[idx].copy()
    up22 = (new == 22) & (edu_old == 2)
    up25 = (new == 25) & (edu_old == 3)
    if up22.any() or up25.any():
        q = np.zeros(len(idx))
        urb = f.urban[idx]
        if up22.any():
            q[up22] = edu_upgrade_prob(22, urb[up22])
        if up25.any():
            q[up25] = edu_upgrade_prob(25, urb[up25])
        f.education[idx[(up22 | up25) & (u_edu < q)]] += 1
    band_old, band_new = size_band(old), size_band(new)
    cross = band_old != band_new
    if cross.any():
        f.size[idx[cross]] = size_from_uniform(u_size[cross], band_new[cross])
    changed = (f.education[idx] != edu_old) | (f.size[idx] != size_old)
    if changed.any():
        rows = idx[changed]
        shift = household_log_earnings_shift(f.education[rows], f.size[rows], f.age[rows], p) - household_log_earnings_shift(
            edu_old[changed], size_old[changed], f.age[rows], p
        )
        f.wage_potential[rows] *= np.exp(growth_exponent(f.wage_potential[rows], calib) * shift)
        f.wealth[rows] *= np.exp(p["population.wealth_income_elasticity"] * shift)


def age_and_turnover(
    f: HouseholdFrame, seed: int, month: int, nominal: ParamLookup, pool: EntrantPool, cov_pct: float, calib: Calib,
) -> np.ndarray:
    """Households have a birthday once a year (row index mod 12 picks the month): wages and wealth follow their
    life-cycle profiles, and a household whose head dies or whose household dissolves is replaced by a newly formed one
    (same slot). Returns the boolean mask of replaced rows. Ages and turnover are identical in every country."""
    n = len(f)
    rng = rng_for(seed, "population.turnover", month)
    idx = np.arange(month % 12, n, 12)
    fresh = np.zeros(n, dtype=bool)
    if len(idx) == 0:
        return fresh
    u_haz, u_edu, u_size = rng.random(len(idx)), rng.random(len(idx)), rng.random(len(idx))
    old = f.age[idx].astype(np.int64)
    new = old + 1
    expo = growth_exponent(f.wage_potential[idx], calib)
    f.wage_potential[idx] *= np.exp(expo * (experience_profile(new, nominal) - experience_profile(old, nominal)))
    f.wealth[idx] *= np.exp(wealth_growth(new, old, nominal))
    f.age[idx] = new.astype(np.int16)
    _life_cycle_updates(f, idx, old, new, u_edu, u_size, nominal, calib)

    gone = idx[u_haz < dissolution_hazard(old)]
    k = len(gone)
    if k:
        take = pool.take(month, k)
        for name in ("age", "education", "region", "urban", "size", "sector", "wage_potential", "wealth"):
            getattr(f, name)[gone] = pool.cols[name][take]
        f.lean[gone] = pool.lean[take]
        f.employment[gone] = EMPLOYED  # labour-force membership and unemployment are settled by adjust_employment
        f.insured[gone] = pool.u_ins[take] < cov_pct / 100.0
        fresh[gone] = True
    return fresh


# --------------------------------------------------------------------------- employment
def _exposure(f: HouseholdFrame, rows: np.ndarray, slot: np.ndarray, u: np.ndarray) -> np.ndarray:
    """Layoff exposure plus Gumbel noise for `rows`: choosing the highest draws households with probability
    proportional to exp(exposure)."""
    return layoff_score(f.age[rows], f.education[rows], f.sector[rows], slot[1][rows]) + gumbel_from_exp(u[rows])


def adjust_employment(
    f: HouseholdFrame, u: np.ndarray, u_pct: float, part_pct: float, slot: np.ndarray, churn: float,
) -> int:
    """Set employment states to hit the participation and unemployment targets with as few changes as possible.

    Labour-force membership is a threshold rule on a persistent attachment score (age, education, fixed per-household
    noise): the `lf_t` most attached households participate. When the target moves, only the households next to the
    threshold change, and as households age they drift across it, which is how retirement happens. Unemployment among
    participants is moved by the exact number needed: layoffs favour high-exposure households (probability proportional
    to exp(score)), hiring is random so the composition of the unemployed stays stable over long runs, and new
    entrants fill an unemployment shortfall first so they are not counted twice. Returns the number of changes.
    Optional `churn` swaps that share of the unemployed with employed households each month (default zero)."""
    n = len(f)
    emp = f.employment
    lf_t = int(np.floor(part_pct / 100.0 * n + 0.5))
    u_t = int(np.floor(u_pct / 100.0 * lf_t + 0.5))
    moved = 0

    if churn > 0:
        un = np.flatnonzero(emp == UNEMPLOYED)
        k = int(round(churn * len(un)))
        if k > 0:
            ed = np.flatnonzero(emp == EMPLOYED)
            emp[_top(un, gumbel_from_exp(u[un]), k)] = EMPLOYED
            emp[_top(ed, _exposure(f, ed, slot, u), k)] = UNEMPLOYED
            moved += 2 * k

    score = lf_score(f.age, f.education, slot[0])
    in_lf = np.zeros(n, dtype=bool)
    if lf_t > 0:
        in_lf[np.argpartition(-score, lf_t - 1)[:lf_t]] = True
    was_lf = emp != OUT_OF_LF
    leave = was_lf & ~in_lf
    enter = np.flatnonzero(~was_lf & in_lf)
    n_leave = int(leave.sum())
    if n_leave:
        emp[leave] = OUT_OF_LF
    moved += n_leave + len(enter)
    n_un = int((emp == UNEMPLOYED).sum())
    if len(enter):
        emp[enter] = EMPLOYED
        if u_t > n_un:
            first = _top(enter, _exposure(f, enter, slot, u), u_t - n_un)
            emp[first] = UNEMPLOYED
            n_un += len(first)
    diff = u_t - n_un
    if diff > 0:
        cand = np.flatnonzero(emp == EMPLOYED)
        rows = _top(cand, _exposure(f, cand, slot, u), diff)
        emp[rows] = UNEMPLOYED
        moved += len(rows)
    elif diff < 0:
        cand = np.flatnonzero(emp == UNEMPLOYED)
        rows = _top(cand, gumbel_from_exp(u[cand]), -diff)
        emp[rows] = EMPLOYED
        moved += len(rows)
    return moved


# --------------------------------------------------------------------------- insurance
def _insurance_score(f: HouseholdFrame, rows: np.ndarray, ln_rel: np.ndarray, slot: np.ndarray, c_inc: float) -> np.ndarray:
    _, children = adults_children(f.size[rows], f.age[rows])
    return 0.6 * (f.employment[rows] == EMPLOYED) + c_inc * ln_rel[rows] + 0.3 * (children > 0) + 0.4 * slot[2][rows]


def adjust_insurance(
    f: HouseholdFrame, u: np.ndarray, cov_pct: float, ln_rel: np.ndarray, slot: np.ndarray, public_spending: float,
    max_move: float,
) -> None:
    """Move insurance status toward the coverage rate by the minimum number of households (at most max_move of all
    households per month). Who gains or loses follows employment, income, children and fixed per-household noise;
    income matters less, and eventually works in reverse, as public coverage spending rises. ln_rel is log net income
    relative to the median."""
    n = len(f)
    target = int(np.floor(cov_pct / 100.0 * n + 0.5))
    diff = int(np.clip(target - int(f.insured.sum()), -int(max_move * n), int(max_move * n)))
    if diff == 0:
        return
    c_inc = 0.35 - 0.9 * min(1.0, public_spending / 6.0)
    rows = np.flatnonzero(~f.insured if diff > 0 else f.insured)
    score = _insurance_score(f, rows, ln_rel, slot, c_inc) + 0.8 * gumbel_from_exp(u[rows])
    if diff > 0:
        f.insured[_top(rows, score, diff)] = True
    else:
        f.insured[_top(rows, -score, -diff)] = False


def initial_insured(
    f: HouseholdFrame, rng: np.random.Generator, cov_pct: float, net: np.ndarray, slot: np.ndarray
) -> np.ndarray:
    n = len(f)
    ln_rel = np.log(np.maximum(net, 1000.0) / max(float(np.median(net)), 1.0))
    rows = np.arange(n)
    score = _insurance_score(f, rows, ln_rel, slot, 0.35) + 0.8 * rng.gumbel(size=n)
    k = int(np.floor(cov_pct / 100.0 * n + 0.5))
    out = np.zeros(n, dtype=bool)
    out[np.argpartition(-score, k - 1)[:k]] = True
    return out


# --------------------------------------------------------------------------- health and crime
def health_target(f: HouseholdFrame, ln_rel: np.ndarray, p: ParamLookup, outcomes_delta: float) -> np.ndarray:
    return (
        0.92 - p["population.health_age_slope"] * np.clip(f.age - 25.0, 0.0, None)
        + p["population.health_income_effect"] * np.tanh(ln_rel)
        + p["population.health_insured_effect"] * f.insured - 0.03 * (f.employment == UNEMPLOYED)
        + p["population.health_outcome_effect"] * outcomes_delta
    )


def update_health(
    f: HouseholdFrame, z: np.ndarray, ln_rel: np.ndarray, p: ParamLookup, outcomes_delta: float, fresh: np.ndarray
) -> None:
    """Health drifts toward an age/income/insurance target; newly formed households start near it."""
    tgt = health_target(f, ln_rel, p, outcomes_delta)
    cur = f.health.astype(np.float64)
    drift = cur + p["population.health_drift_rate"] * (tgt - cur) + p["population.health_noise"] * z
    out = np.where(fresh, tgt + 0.10 * z, drift)
    f.health = np.clip(out, 0.02, 1.0).astype(np.float32)


def draw_crime(
    f: HouseholdFrame, u: np.ndarray, net: np.ndarray, med_net: float, violent: float, prop: float, p: ParamLookup
) -> None:
    """crime_victim this month: probability proportional to the crime rates, household size, urbanicity and low income,
    scaled so the average matches the rate per 100k persons."""
    size = f.size.astype(np.float64)
    mult = np.array([p["population.crime_rural_multiplier"], 1.0, p["population.crime_urban_multiplier"]])[f.urban]
    w = mult * (1.0 + 0.25 * (net < 0.6 * med_net)) * size
    per_hh = (violent + prop) / 100_000.0 * size.sum() / 12.0 * w / w.sum()
    f.crime_victim = u < np.minimum(per_hh, 0.5)
