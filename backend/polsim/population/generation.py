"""Joint distribution of household attributes.

Used by `Population.generate` (whole population) and by household turnover in `Population.step` (a few rows per month).
All money here is in baseline-productivity dollars: current real dollars are these times real_wage_index / 100.

Demographic tables are rounded approximations of Census/ACS household-head distributions (age, household size,
region, urbanicity) and of BLS/CPS education and industry mixes. They are shape data, not tunable engine parameters.
Economic parameters (premia, dispersion, yields) live in data/parameters/population.yaml.
"""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from ..contracts.frame import EMPLOYED, OUT_OF_LF, UNEMPLOYED
from ..contracts.interfaces import ParamLookup

N_REGIONS = 8
REGION_NAMES = ("Northeast", "Mid-Atlantic", "Great Lakes", "Plains", "Southeast", "Gulf South", "Mountain West", "Pacific")
REGION_SHARES = np.array([0.06, 0.12, 0.15, 0.07, 0.20, 0.14, 0.09, 0.17])
URBAN_NAMES = ("rural", "suburban", "urban")
URBAN_BY_REGION = np.array([
    [0.20, 0.50, 0.30], [0.10, 0.50, 0.40], [0.17, 0.50, 0.33], [0.32, 0.38, 0.30],
    [0.22, 0.50, 0.28], [0.18, 0.48, 0.34], [0.18, 0.47, 0.35], [0.08, 0.47, 0.45],
])
REGION_WAGE = np.array([0.08, 0.06, -0.02, -0.05, -0.06, -0.08, -0.01, 0.10])
URBAN_WAGE_SHAPE = np.array([-0.5, 0.0, 0.5])  # times the `urban_premium` parameter

AGE_MIN, AGE_MAX = 18, 90
_AGE_EDGES = np.array([18, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 91])
_AGE_BIN_W = np.array([0.05, 0.08, 0.09, 0.09, 0.09, 0.08, 0.08, 0.08, 0.08, 0.075, 0.065, 0.045, 0.03, 0.02])

EDU_BASE = np.array([0.10, 0.27, 0.28, 0.21, 0.14])
EDU_COHORT_TILT = np.array([-0.2, -0.08, 0.0, 0.1, 0.1])  # per 20 years younger than 45 (kept small: the model has no cohort drift)
EDU_URBAN_MULT = np.array([[1.3, 1.1, 1.0, 0.65, 0.55], [1.0, 1.0, 1.0, 1.1, 1.1], [0.9, 0.95, 1.0, 1.25, 1.3]])

SECTOR_BASE = np.array([0.12, 0.15, 0.10, 0.06, 0.22, 0.17, 0.04, 0.14])
SECTOR_EDU_MULT = np.array([
    [1.4, 0.15, 1.5, 1.8, 0.5, 1.8, 1.8, 0.5],
    [1.2, 0.4, 1.7, 1.7, 0.7, 1.4, 1.4, 0.8],
    [1.1, 0.8, 1.0, 1.0, 1.1, 1.1, 0.9, 1.1],
    [0.9, 1.7, 0.5, 0.4, 1.5, 0.6, 0.5, 1.3],
    [0.6, 1.9, 0.2, 0.2, 1.6, 0.3, 0.3, 1.5],
])
SECTOR_URBAN_MULT = np.array([
    [0.8, 0.5, 1.2, 1.3, 0.9, 0.9, 4.0, 1.0],
    [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.7, 1.0],
    [1.1, 1.3, 0.8, 0.8, 1.0, 1.1, 0.2, 1.0],
])

# household size 1..6 by age band (<30, 30-54, 55-74, 75+)
_SIZE_BY_AGE = np.array([
    [0.35, 0.30, 0.17, 0.11, 0.05, 0.02], [0.16, 0.28, 0.20, 0.22, 0.10, 0.04],
    [0.30, 0.46, 0.11, 0.08, 0.03, 0.02], [0.50, 0.38, 0.06, 0.04, 0.015, 0.005],
])

# lean utilities (columns R, D, L, I). Intercepts are calibrated so the marginals match baseline.yaml.
_URB = np.array([[0.75, 0.05, -0.55], [-0.70, 0.10, 0.65], [0.05, 0.10, -0.05], [0.10, 0.0, -0.10]])
_EDU = np.array([
    [0.15, 0.25, 0.15, -0.25, -0.65], [0.05, -0.15, 0.0, 0.25, 0.70],
    [-0.10, 0.0, 0.10, 0.15, 0.10], [0.35, 0.10, 0.0, -0.15, -0.20],
])
_REG = np.array([
    [-0.20, -0.10, 0.05, 0.30, 0.25, 0.35, 0.20, -0.35], [0.30, 0.25, 0.05, -0.25, -0.10, -0.30, -0.05, 0.40],
    [0.0, -0.05, 0.0, 0.05, 0.0, 0.0, 0.30, 0.20], np.zeros(8),
])
_SEC = np.array([
    [0.0, -0.10, 0.20, 0.30, -0.15, 0.0, 0.50, -0.20], [0.0, 0.20, -0.05, -0.20, 0.30, 0.05, -0.40, 0.40],
    [0.0, 0.30, 0.0, 0.05, -0.10, 0.0, 0.0, -0.40], np.zeros(8),
])
LEAN_NOISE = 1.0

RACE_GROUPS = ("white", "black", "hispanic", "asian", "other")
# race/ethnicity share by region (rows) for the persona layer; columns follow RACE_GROUPS
RACE_BY_REGION = np.array([
    [0.76, 0.06, 0.10, 0.05, 0.03], [0.58, 0.16, 0.14, 0.09, 0.03], [0.74, 0.12, 0.07, 0.04, 0.03],
    [0.80, 0.05, 0.10, 0.03, 0.02], [0.56, 0.25, 0.12, 0.04, 0.03], [0.46, 0.18, 0.31, 0.03, 0.02],
    [0.66, 0.03, 0.22, 0.04, 0.05], [0.44, 0.05, 0.28, 0.18, 0.05],
])


# --------------------------------------------------------------------------- helpers
def categorical(rng: np.random.Generator, probs: np.ndarray) -> np.ndarray:
    """Row-wise categorical draw; probs is (n, k), rows need not sum to 1."""
    c = np.cumsum(probs, axis=1)
    u = rng.random(len(probs))[:, None] * c[:, -1:]
    return np.minimum((u > c).sum(axis=1), probs.shape[1] - 1)


def experience_profile(age: np.ndarray | float, p: ParamLookup) -> np.ndarray:
    """Log earnings profile over the life cycle (Mincer quadratic to 60, gentle decline after)."""
    a = np.asarray(age, dtype=np.float64)
    x = np.clip(a - 25.0, 0.0, 35.0)
    return p["population.experience_linear"] * x + p["population.experience_quad"] * x * x - 0.02 * np.clip(a - 60.0, 0, None)


def wealth_profile(age: np.ndarray | float) -> np.ndarray:
    """Log median wealth (in units of annual earnings) over the life cycle: accumulate to ~62, draw down after 75."""
    a = np.asarray(age, dtype=np.float64)
    return -1.2 + 2.0 * np.clip((a - 22.0) / 40.0, 0.0, 1.0) - 0.03 * np.clip(a - 75.0, 0.0, None)


def wealth_growth(new_age: np.ndarray | float, old_age: np.ndarray | float, p: ParamLookup) -> np.ndarray:
    """Log change in a household's wealth when its head moves from old_age to new_age: the life-cycle profile plus the
    wealth-income elasticity times the change in the earnings profile. Used at every birthday and to place the tail, so a
    household aged forward is distributed like one drawn fresh at the new age."""
    return (wealth_profile(new_age) - wealth_profile(old_age)
            + p["population.wealth_income_elasticity"] * (experience_profile(new_age, p) - experience_profile(old_age, p)))


@lru_cache(maxsize=1)
def _age_tables() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(age pmf over 18..90, annual household dissolution hazard by age, entry pmf by age) forming a stationary
    population: s(a+1) = s(a) (1 - hazard(a)) + entry(a+1)."""
    ages = np.arange(AGE_MIN, AGE_MAX + 1)
    centers = (_AGE_EDGES[:-1] + _AGE_EDGES[1:] - 1) / 2.0
    density = _AGE_BIN_W / np.diff(_AGE_EDGES)
    s = np.interp(ages, centers, density)
    s = s / s.sum()
    haz = np.zeros(len(ages))
    haz[:-1] = np.clip(1.0 - s[1:] / s[:-1], 0.0, 0.5)
    haz[-1] = 1.0
    entry = np.zeros(len(ages))
    entry[0] = s[0]
    entry[1:] = np.clip(s[1:] - s[:-1] * (1.0 - haz[:-1]), 0.0, None)
    # outflow = inflow by construction up to clipping; renormalize entry to match outflow
    outflow = float((s * haz).sum())
    entry = entry * (outflow / entry.sum())
    return s, haz, entry


def age_pmf() -> np.ndarray:
    return _age_tables()[0]


def dissolution_hazard(age: np.ndarray) -> np.ndarray:
    return _age_tables()[1][np.clip(age - AGE_MIN, 0, AGE_MAX - AGE_MIN)]


def draw_ages(rng: np.random.Generator, k: int, entry: bool) -> np.ndarray:
    pmf = _age_tables()[2 if entry else 0]
    return (AGE_MIN + rng.choice(len(pmf), size=k, p=pmf / pmf.sum())).astype(np.int16)


def slot_noise(n: int) -> np.ndarray:
    """Fixed quasi-random logistic noise per household slot, shape (3, n): labour force, layoff, insurance. These make
    who moves first stable across months (stickiness) without storing extra state."""
    idx = np.arange(n, dtype=np.float64) + 0.5
    out = np.empty((3, n))
    for j, mult in enumerate((0.6180339887498949, 0.7548776662466927, 0.5698402909980532)):
        u = (idx * mult) % 1.0
        out[j] = np.log(u / (1.0 - u))
    return out


@lru_cache(maxsize=4)
def slot_noise_cached(n: int) -> np.ndarray:
    return slot_noise(n)


def adults_children(size: np.ndarray, age: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Adults and children per household. Heads 55+ with more than two members are assumed to live with adults."""
    s = size.astype(np.float64)
    adults = np.where(s <= 2, s, np.where(age >= 55, s, 2.0))
    return adults, s - adults


# --------------------------------------------------------------------------- lean
def lean_utilities(
    age: np.ndarray, edu: np.ndarray, urban: np.ndarray, region: np.ndarray, sector: np.ndarray, ln_rel_wage: np.ndarray,
) -> np.ndarray:
    """Systematic part of the lean utilities (n, 4) for R, D, L, I; no intercept, no noise."""
    a = age.astype(np.float64)
    inc = np.clip(ln_rel_wage, -1.5, 1.5)
    u = np.empty((len(a), 4))
    u[:, 0] = _URB[0][urban] + _EDU[0][edu] + _REG[0][region] + _SEC[0][sector] + 0.018 * (a - 45.0) + 0.15 * inc
    u[:, 1] = _URB[1][urban] + _EDU[1][edu] + _REG[1][region] + _SEC[1][sector] - 0.020 * (a - 45.0) - 0.05 * inc
    u[:, 2] = _URB[2][urban] + _EDU[2][edu] + _REG[2][region] + _SEC[2][sector] + 0.5 - 0.03 * np.clip(a - 25.0, 0, 40) + 0.10 * inc
    u[:, 3] = _URB[3][urban] + _EDU[3][edu] + _REG[3][region] + 0.012 * (45.0 - a) - 0.15 * inc
    return u


def draw_lean(rng: np.random.Generator, util: np.ndarray, intercepts: np.ndarray) -> np.ndarray:
    g = rng.gumbel(size=util.shape) * LEAN_NOISE
    return np.argmax(util + intercepts + g, axis=1).astype(np.int8)


def calibrate_lean_intercepts(util: np.ndarray, target: np.ndarray, rng: np.random.Generator, iters: int = 60) -> tuple[np.ndarray, np.ndarray]:
    """Find intercepts so that argmax(util + b + gumbel) reproduces `target` shares on this sample. Returns (b, lean)."""
    g = rng.gumbel(size=util.shape) * LEAN_NOISE
    b = np.zeros(4)
    n = len(util)
    for _ in range(iters):
        lean = np.argmax(util + b + g, axis=1)
        share = np.bincount(lean, minlength=4) / n
        b += 0.8 * np.log(target / np.maximum(share, 1e-6))
        b -= b.mean()
    return b, np.argmax(util + b + g, axis=1).astype(np.int8)


# --------------------------------------------------------------------------- calibration
@dataclass(frozen=True)
class Calib:
    """Calibration of one generated population to baseline.yaml. It is a pure function of (seed, n), so households formed
    later in the run (turnover) are drawn from exactly the same calibrated distribution as the initial ones."""

    scale: float = 1.0
    g_lo: float = 1.0
    """Power applied to earnings below the lower pivot (dispersion of the lower half: moves the gini)."""
    g_hi: float = 1.0
    """Power applied to earnings above the upper pivot (fatness of the top tail: moves the top-decile share)."""
    p_lo: float = 1.0
    p_hi: float = 1.0
    nonwork: float = 1.0
    """Multiplier on the income of households without a working head (moves the poverty rate)."""


def apply_calib(wage: np.ndarray, wealth: np.ndarray, c: Calib) -> tuple[np.ndarray, np.ndarray]:
    w = wage.copy()
    hi, lo = w > c.p_hi, w < c.p_lo
    w[hi] = c.p_hi * (w[hi] / c.p_hi) ** c.g_hi
    w[lo] = c.p_lo * (w[lo] / c.p_lo) ** c.g_lo
    return w * c.scale, wealth * c.scale


def edu_probs(ages: np.ndarray, urban: np.ndarray) -> np.ndarray:
    """Unnormalized education probabilities (n, 5): cohort tilt by age and an urban tilt."""
    tilt = np.exp(EDU_COHORT_TILT[None, :] * ((45.0 - ages.astype(np.float64)) / 20.0)[:, None])
    return EDU_BASE[None, :] * tilt * EDU_URBAN_MULT[urban]


def edu_upgrade_prob(new_age: int, urban: np.ndarray) -> np.ndarray:
    """Probability, at the birthday that reaches `new_age` (22 or 25), that a household holding the capped degree has in
    fact completed the next one. Heads younger than 22 are drawn with at most some college and younger than 25 with at
    most a bachelor's; this releases the held-back mass so the education mix by age stays stationary."""
    pe = edu_probs(np.full(len(urban), new_age), urban)
    if new_age == 22:
        return (pe[:, 3] + pe[:, 4]) / (pe[:, 2] + pe[:, 3] + pe[:, 4])
    return pe[:, 4] / (pe[:, 3] + pe[:, 4])


def size_band(age: np.ndarray) -> np.ndarray:
    return np.where(age < 30, 0, np.where(age < 55, 1, np.where(age < 75, 2, 3)))


def size_from_uniform(u: np.ndarray, band: np.ndarray) -> np.ndarray:
    cum = np.cumsum(_SIZE_BY_AGE[band], axis=1)
    return np.minimum(1 + (u[:, None] > cum).sum(axis=1), 6).astype(np.int8)


def household_log_earnings_shift(edu: np.ndarray, size: np.ndarray, age: np.ndarray, p: ParamLookup) -> np.ndarray:
    """The part of log earnings that depends on education and on the number of adults (used to re-level earnings when
    either changes during the life cycle)."""
    prem = np.array([
        p["population.edu_premium_no_diploma"], 0.0, p["population.edu_premium_some_college"],
        p["population.edu_premium_bachelors"], p["population.edu_premium_graduate"],
    ])
    adults, _ = adults_children(size, age)
    return prem[edu] + p["population.two_adult_premium"] * (adults >= 2) + 0.04 * np.maximum(adults - 2, 0)


def growth_exponent(w: np.ndarray, c: Calib) -> np.ndarray:
    """Local elasticity of the calibration warp at earnings w. Multiplying a calibrated earnings level by
    exp(exponent * delta) keeps a household that ages by delta log points where a fresh draw with the same residual would be."""
    w_raw = w / c.scale
    return np.where(w_raw > c.p_hi, c.g_hi, np.where(w_raw < c.p_lo, c.g_lo, 1.0))


# --------------------------------------------------------------------------- household draw
def draw_households(rng: np.random.Generator, k: int, p: ParamLookup, ages: np.ndarray) -> dict[str, np.ndarray]:
    """Draw k households with the given head ages. Returns demographics, base-unit earnings and wealth, and the
    systematic lean utilities (the caller assigns lean so it can calibrate intercepts)."""
    region = rng.choice(N_REGIONS, size=k, p=REGION_SHARES).astype(np.int8)
    urban = categorical(rng, URBAN_BY_REGION[region]).astype(np.int8)

    # education: cohort tilt by age and urbanicity; degrees that need more years than the head has had are held back
    # (the mass goes to the next lower degree) and released at ages 22 and 25 (dynamics.age_and_turnover)
    pe = edu_probs(ages, urban)
    young = ages < 22
    pe[young, 2] += pe[young, 3] + pe[young, 4]
    pe[young, 3] = 0.0
    pe[young, 4] = 0.0
    mid = (ages >= 22) & (ages < 25)
    pe[mid, 3] += pe[mid, 4]
    pe[mid, 4] = 0.0
    edu = categorical(rng, pe).astype(np.int8)

    ps = SECTOR_BASE[None, :] * SECTOR_EDU_MULT[edu] * SECTOR_URBAN_MULT[urban]
    sector = categorical(rng, ps).astype(np.int8)

    size = (1 + categorical(rng, _SIZE_BY_AGE[size_band(ages)])).astype(np.int8)
    adults, _ = adults_children(size, ages)

    prem_edu = np.array([
        p["population.edu_premium_no_diploma"], 0.0, p["population.edu_premium_some_college"],
        p["population.edu_premium_bachelors"], p["population.edu_premium_graduate"],
    ])
    prem_sec = np.array([p[f"population.sector_premium_{s}"] for s in (
        "services", "professional", "manufacturing", "construction", "health_education", "retail_hospitality",
        "energy_agriculture", "public")])
    ln_w = (
        prem_edu[edu] + prem_sec[sector] + REGION_WAGE[region] + URBAN_WAGE_SHAPE[urban] * p["population.urban_premium"]
        + experience_profile(ages, p) + p["population.two_adult_premium"] * (adults >= 2) + 0.04 * np.maximum(adults - 2, 0)
        + p["population.wage_sigma"] * rng.standard_normal(k)
    )
    # a small block of very high earners (owners, executives, specialists) fattens the upper tail
    boost = rng.random(k) < p["population.top_earner_share"]
    ln_w = ln_w + boost * (p["population.top_earner_premium"] + 0.35 * rng.standard_normal(k))
    wage = p["population.earnings_level"] * np.exp(ln_w)

    # wealth: log-normal around a life-cycle profile that rises with earnings, a block with almost none, a Pareto tail
    rel = ln_w + 0.0  # log earnings relative to the reference level (the reference itself is 1.0)
    wealth = p["population.earnings_level"] * np.exp(
        wealth_profile(ages) + p["population.wealth_income_elasticity"] * rel + p["population.wealth_sigma"] * rng.standard_normal(k)
    )
    near_zero = rng.random(k) < np.where(ages < 35, 0.16, 0.09) + 0.05 * (edu == 0)
    wealth = np.where(near_zero, rng.random(k) * 0.02 * p["population.earnings_level"], wealth)
    tail = rng.random(k) < p["population.wealth_tail_share"]
    # truncated Pareto: u runs over (xm/xmax)^alpha .. 1 so wealth stays between tail_min and tail_max multiples of earnings
    umin = (p["population.wealth_tail_min"] / p["population.wealth_tail_max"]) ** p["population.wealth_tail_alpha"]
    pareto = p["population.earnings_level"] * p["population.wealth_tail_min"] * (umin + (1.0 - umin) * rng.random(k)) ** (-1.0 / p["population.wealth_tail_alpha"])
    pareto = pareto * np.exp(wealth_growth(ages, 62.0, p))  # tail households follow the life cycle too
    wealth = np.where(tail, pareto, wealth)

    return {
        "age": ages.astype(np.int16), "education": edu, "region": region, "urban": urban, "size": size,
        "sector": sector, "wage_potential": wage, "wealth": wealth,
        "lean_util": lean_utilities(ages, edu, urban, region, sector, ln_w),
    }


# --------------------------------------------------------------------------- employment propensity
_LF_BY_AGE_X = np.array([18.0, 22.0, 25.0, 54.0, 60.0, 64.0, 69.0, 75.0, 90.0])
_LF_BY_AGE_P = np.array([0.55, 0.72, 0.83, 0.84, 0.70, 0.45, 0.25, 0.10, 0.04])
_LF_EDU = np.array([-0.9, -0.2, 0.0, 0.5, 0.7])
_LAYOFF_EDU = np.array([0.9, 0.35, 0.1, -0.4, -0.6])
_LAYOFF_SEC = np.array([0.0, -0.2, 0.15, 0.5, -0.3, 0.35, 0.2, -0.6])


_AGES = np.arange(0, 121)
_LF_LOGIT = np.log(np.interp(_AGES.astype(np.float64), _LF_BY_AGE_X, _LF_BY_AGE_P) / (1.0 - np.interp(_AGES.astype(np.float64), _LF_BY_AGE_X, _LF_BY_AGE_P)))


def lf_score(age: np.ndarray, edu: np.ndarray, slot: np.ndarray) -> np.ndarray:
    """Log-odds of being in the labour force (higher = more attached). `slot` is the fixed per-slot noise."""
    return _LF_LOGIT[age] + _LF_EDU[edu] + 0.5 * slot


def layoff_score(age: np.ndarray, edu: np.ndarray, sector: np.ndarray, slot: np.ndarray) -> np.ndarray:
    """Log-odds style exposure to unemployment (higher = laid off first)."""
    return _LAYOFF_EDU[edu] + _LAYOFF_SEC[sector] + 0.5 * (age < 25) + 0.6 * slot


def gumbel_from_exp(e: np.ndarray) -> np.ndarray:
    """Standard Gumbel from standard exponential draws: if E ~ Exp(1) then -log(E) ~ Gumbel(0, 1)."""
    return -np.log(e)


def assign_employment(
    rng: np.random.Generator, age: np.ndarray, edu: np.ndarray, sector: np.ndarray, slot: np.ndarray, u_pct: float, part_pct: float
) -> np.ndarray:
    """Exact participation and unemployment counts: the most attached households participate (the same threshold rule as
    dynamics.adjust_employment), and unemployment is spread over participants by exposure plus noise."""
    n = len(age)
    lf_n = int(np.floor(part_pct / 100.0 * n + 0.5))
    u_n = int(np.floor(u_pct / 100.0 * lf_n + 0.5))
    emp = np.full(n, OUT_OF_LF, dtype=np.int8)
    in_lf = np.argpartition(-lf_score(age, edu, slot[0]), max(lf_n - 1, 0))[:lf_n]
    emp[in_lf] = EMPLOYED
    if u_n > 0:
        ls = layoff_score(age[in_lf], edu[in_lf], sector[in_lf], slot[1][in_lf]) + rng.gumbel(size=lf_n)
        emp[in_lf[np.argpartition(-ls, u_n - 1)[:u_n]]] = UNEMPLOYED
    return emp
