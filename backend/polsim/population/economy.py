"""Household incomes, taxes, transfers and distribution statistics (one vectorized pass).

Money conventions : `wage_potential` and `wealth` in the frame are in
baseline-productivity dollars; current real dollars are those times real_wage_index/100. Levers quoted in dollars
(standard deduction, UBI, child credit, minimum wage, wealth-tax threshold) are fixed in real terms, so real wage
growth slowly erodes them relative to incomes, as price indexation does in practice.

Statistic definitions (the same for every country):
- gini, median income, top-decile share: household net income (after tax and transfers), not size-equivalized,
  every household counts once.
- poverty rate: share of persons (households weighted by size) whose size-equivalized net income (income / sqrt(size))
  is below a fixed real line calibrated so that poverty is 19% at the baseline. The line follows the shared baseline growth trend
  with an elasticity parameter (1.0 = line tracks productivity growth, 0 = strictly fixed in real terms).
"""

import math
from dataclasses import dataclass

import numpy as np

from ..contracts.frame import EMPLOYED, OUT_OF_LF, UNEMPLOYED, HouseholdFrame
from ..contracts.interfaces import DistributionStats, ParamLookup
from .generation import adults_children


@dataclass
class Economy:
    market: np.ndarray
    net: np.ndarray
    stats: DistributionStats
    flows: dict[str, float]
    """Mean annual $ per household (current real dollars) for each tax and transfer."""
    wealth_tax: np.ndarray | None = None


def _pool(pct: float, gdp_pc: float, mean_size: float, n: int) -> float:
    """Annual $ for a program funded at pct % of GDP: GDP per household is gdp_per_capita times mean household size."""
    return pct / 100.0 * gdp_pc * mean_size * n


def _share_out(pool: float, w_before: np.ndarray, w_after: np.ndarray | None = None) -> np.ndarray:
    tot = float(w_before.sum())
    if pool <= 0.0 or tot <= 0.0:
        return np.zeros(len(w_before))
    return pool * (w_before if w_after is None else w_after) / tot


TREND = float(np.exp(0.016))
"""Shared baseline growth path per year. The poverty line follows this, never a country's own wages: otherwise a country
that raised wages would also raise its own poverty line and get no credit."""


def distribution_stats(net: np.ndarray, size: np.ndarray, trend: float, p: ParamLookup) -> DistributionStats:
    n = len(net)
    s = np.sort(net)
    tot = float(s.sum())
    mid = n // 2
    median = float(s[mid]) if n % 2 else 0.5 * float(s[mid - 1] + s[mid])
    if tot <= 0.0:
        return DistributionStats(gini=0.0, poverty_rate=100.0, median_income=median, mean_net_income=0.0, top_decile_share=10.0)
    ranks = np.arange(1, n + 1, dtype=np.float64)
    gini = float((2.0 * np.dot(ranks, s)) / (n * tot) - (n + 1.0) / n)
    top = float(s[int(0.9 * n):].sum() / tot * 100.0)
    line = p["population.poverty_line"] * trend ** p["population.poverty_line_trend_elasticity"]
    sz = size.astype(np.float64)
    poor = float(sz[(net / np.sqrt(sz)) < line].sum() / sz.sum() * 100.0)
    return DistributionStats(gini=gini, poverty_rate=poor, median_income=median, mean_net_income=tot / n, top_decile_share=top)


def compute_economy(
    f: HouseholdFrame, lev: dict[str, float], met: dict[str, float], p: ParamLookup, slot_ui: np.ndarray,
    month: int = 0,
) -> Economy:
    """Earnings, taxes, transfers and statistics for the frame's current employment state. Programs whose lever is
    zero cost nothing, so the baseline path is cheap."""
    n = len(f)
    g = met["real_wage_index"] / 100.0
    emp = f.employment
    employed = emp == EMPLOYED
    retired = (emp == OUT_OF_LF) & (f.age >= 62)
    two = f.size >= 2  # two or more adults
    gdp_pc = met["gdp_per_capita"]
    flows: dict[str, float] = {}

    # ---- earnings and capital income
    W = f.wage_potential * g
    head_share, informal = p["population.head_share"], p["population.informal_support"]
    coef = np.where(two, 1.0 - head_share + informal, informal)
    coef[retired] = p["population.pension_ratio"]
    other = coef * W
    other *= p["population.nonwork_scale"]
    mw = lev["minimum_wage"] * p["population.annual_hours"]
    earn_emp = np.maximum(W, mw * np.where(two, math.exp(p["population.two_adult_premium"]), 1.0)) if mw > 0 else W
    earn = np.where(employed, earn_emp, other)
    wealth_eff = f.wealth * g
    cap = (p["population.capital_yield"] * g) * f.wealth
    market = earn + cap

    k40, k50, k90 = int(0.4 * (n - 1)), n // 2, int(0.9 * (n - 1))
    part = np.partition(market, [k40, k50, k90])
    b1, b2, med_mk = float(part[k40]), float(part[k90]), float(part[k50])

    # ---- income tax by percentile bands with a standard deduction; capital gains tax on capital income
    d = lev["tax_standard_deduction"]
    r1, r2, r3 = lev["tax_income_low"] / 100.0, lev["tax_income_mid"] / 100.0, lev["tax_income_high"] / 100.0
    rc = lev["tax_capital_gains"] / 100.0
    if r1 == r2 == r3 and d == 0.0:
        pre = earn * (1.0 - r1) + cap * (1.0 - rc)
        flows["income_tax"] = r1 * float(earn.mean())
    else:
        low = np.clip(np.minimum(earn, b1) - d, 0.0, None)
        mid = np.clip(np.minimum(earn, b2) - max(b1, d), 0.0, None)
        high = np.clip(earn - max(b2, d), 0.0, None)
        tax_inc = r1 * low + r2 * mid + r3 * high
        pre = market - tax_inc - rc * cap
        flows["income_tax"] = float(tax_inc.mean())
    flows["capital_gains_tax"] = rc * float(cap.mean())
    if lev["tax_payroll"] > 0:
        payroll = (lev["tax_payroll"] / 100.0 * p["population.payroll_worker_share"]) * np.where(employed, earn, 0.0)
        pre = pre - payroll
        flows["payroll_tax_worker_share"] = float(payroll.mean())
    wealth_tax = None
    if lev["tax_wealth"] > 0:
        wealth_tax = lev["tax_wealth"] / 100.0 * np.clip(wealth_eff - p["population.wealth_tax_threshold"], 0.0, None)
        pre = pre - wealth_tax
        flows["wealth_tax"] = float(wealth_tax.mean())
    if lev["tax_estate"] > 0:
        haz = np.minimum(0.0025 * np.exp(0.085 * (f.age.astype(np.float64) - 40.0)), 0.25)
        estate = lev["tax_estate"] / 100.0 * np.clip(wealth_eff - p["population.estate_exemption"], 0.0, None) * haz
        pre = pre - estate
        flows["estate_tax"] = float(estate.mean())

    # ---- transfers (programs funded as % GDP are shared out by eligibility weights; the pool is gdp_pc * mean size * n)
    transfers = _transfers(f, lev, p, slot_ui, flows, earn, market, W, employed, retired, two, b2, med_mk, gdp_pc, n)
    if transfers is not None:
        pre = pre + transfers

    # ---- consumption taxes (regressive: the share of income spent falls with income)
    net = pre
    sales_rate, carbon = lev["tax_sales"] / 100.0, lev["tax_carbon"]
    if sales_rate > 0 or carbon > 0:
        size = f.size.astype(np.float64)
        x = np.maximum(pre, 1.0) / max(med_mk, 1.0)
        if sales_rate > 0:
            cshare = p["population.consumption_floor"] + p["population.consumption_span"] / (1.0 + x ** p["population.consumption_curve"])
            sales = sales_rate * cshare * np.maximum(pre, 0.0)
            net = net - sales
            flows["sales_tax"] = float(sales.mean())
        if carbon > 0:
            w = size * x ** p["population.carbon_income_elasticity"]
            carbon_tax = carbon * (met["emissions"] * size.sum() * w / w.sum())
            net = net - carbon_tax
            flows["carbon_tax"] = float(carbon_tax.mean())
    net = np.maximum(net, 0.0)
    return Economy(market=market, net=net, stats=distribution_stats(net, f.size, TREND ** (month / 12.0), p), flows=flows, wealth_tax=wealth_tax)


def _transfers(
    f: HouseholdFrame, lev: dict[str, float], p: ParamLookup, slot_ui: np.ndarray, flows: dict[str, float],
    earn: np.ndarray, market: np.ndarray, W: np.ndarray, employed: np.ndarray, retired: np.ndarray, two: np.ndarray,
    b2: float, med_mk: float, gdp_pc: float, n: int,
) -> np.ndarray | None:
    """Sum of all transfer programs, or None when every program lever is zero. Records each program in `flows`."""
    programs = ("net_ubi", "tax_child_credit", "net_eitc", "net_cash_welfare", "net_unemployment_insurance", "net_pension",
                "housing_public_investment", "housing_homebuyer_support")
    if not any(lev[k] > 0 for k in programs):
        return None
    adults, children = adults_children(f.size, f.age)
    takes = slot_ui < p["population.benefit_take_up"]  # the same households miss out every month
    mean_size = float(f.size.mean())
    total = np.zeros(n)

    def add(name: str, amount: np.ndarray) -> None:
        nonlocal total
        total = total + amount
        flows[name] = flows.get(name, 0.0) + float(amount.mean())

    if lev["net_ubi"] > 0:
        add("ubi", lev["net_ubi"] * adults)
    if lev["tax_child_credit"] > 0:
        phase = np.clip(1.0 - np.maximum(market - b2, 0.0) / max(b2, 1.0), 0.0, 1.0)
        add("child_credit", lev["tax_child_credit"] * children * phase)
    if lev["net_eitc"] > 0:
        x = earn / max(med_mk, 1.0)
        shape = np.minimum(x / 0.3, 1.0) * np.clip((1.1 - x) / 0.55, 0.0, 1.0)
        w = np.where(employed & takes, shape * (1.0 + 0.5 * children), 0.0)
        add("eitc", _share_out(_pool(lev["net_eitc"], gdp_pc, mean_size, n), w))
    if lev["net_cash_welfare"] > 0:
        w0 = np.clip(1.0 - market / (0.75 * max(med_mk, 1.0)), 0.0, 1.0) * (1.0 + 0.5 * children) * takes
        req = lev["net_work_requirements"] / 100.0
        w1 = np.where(~employed & (f.age < 62), w0 * (1.0 - 0.7 * req), w0) if req > 0 else w0
        add("cash_welfare", _share_out(_pool(lev["net_cash_welfare"], gdp_pc, mean_size, n), w0, w1))
    if lev["net_unemployment_insurance"] > 0:
        hs = np.where(two, p["population.head_share"], 1.0)
        elig = (f.employment == UNEMPLOYED) & (slot_ui < p["population.ui_eligible_share"])
        add("unemployment_insurance", np.where(elig, lev["net_unemployment_insurance"] / 100.0 * hs * W, 0.0))
    if lev["net_pension"] > 0:
        add("pensions", _share_out(_pool(lev["net_pension"], gdp_pc, mean_size, n), np.where(retired, np.sqrt(W) * adults, 0.0)))
    if lev["housing_public_investment"] > 0:
        w = np.clip(1.0 - market / (0.8 * max(med_mk, 1.0)), 0.0, 1.0) * (1.0 + 0.3 * children) * takes
        add("housing_aid", _share_out(_pool(lev["housing_public_investment"], gdp_pc, mean_size, n), w))
    if lev["housing_homebuyer_support"] > 0:
        x = market / max(med_mk, 1.0)
        w = ((f.age >= 25) & (f.age <= 44)) * np.clip(1.0 - np.abs(x - 1.1) / 0.6, 0.0, 1.0)
        add("housing_aid", _share_out(_pool(lev["housing_homebuyer_support"], gdp_pc, mean_size, n), w))
    return total
