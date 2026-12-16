"""Fiscal module: revenue, spending, deficit, debt_to_gdp, interest_cost, bond_rate.

Revenue is the sum of tax bases times rates with behavioural responses (everything is a ratio to the baseline lever
value, so the baseline reproduces exactly 6.5% of GDP):
* income tax by group (bottom 40% / middle 50% / top 10%): taxable income responds to the combined marginal wedge
  (income + half of payroll + half of sales tax) with an elasticity of taxable income; the revenue-maximizing top rate
  comes out near 70% for a 0.4 elasticity (Saez, Slemrod & Giertz 2012; Diamond & Saez 2011). Payroll and sales
  taxes are flatter (small elasticity). Corporate and capital gains taxes use profit-shifting / realization
  responses; wealth and estate taxes use avoidance semi-elasticities. Enforcement shrinks the tax gap.
* Cyclical components give automatic stabilizers (revenue and transfers).
Spending sums the percent-of-GDP levers plus dollar-valued programs scaled by GDP per capita (UBI per adult, child
credit per child, UI, paid leave, pensions). Interest uses the average coupon on the debt stock, which adjusts slowly
to the bond rate. Debt follows the identity d(debt) = deficit + sfa - (g + pi) * debt (sfa is a stock-flow adjustment
chosen so the baseline debt ratio is stationary). A balanced-budget rule trims program spending toward zero
deficit; a smooth sovereign-debt stress variable raises the bond rate, drags output and forces austerity.
`compute_budget` is shared with `engine.budget.estimate_budget_impact`.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace

from ...contracts.common import LeverValue
from ...contracts.interfaces import ModuleContext, ModuleResult, ParamLookup
from ..util import LEVER_PREFIX, adjust, alpha, bl, prev, sigmoid

PCT_GDP_LEVERS = (
    "spend_defense", "spend_infrastructure", "spend_rnd", "spend_admin", "spend_business_subsidies",
    "health_public_spending", "public_health_prevention", "labor_job_training", "energy_clean_subsidy",
    "housing_public_investment", "housing_homebuyer_support", "edu_k12_public_funding", "edu_higher_ed_subsidy",
    "edu_early_childhood", "edu_vocational", "net_cash_welfare", "net_eitc", "crime_police_spending",
    "crime_justice_spending", "drug_treatment_funding",
)
CUT_LEVERS = (*PCT_GDP_LEVERS, "net_pension", "net_ubi", "tax_child_credit")
"""Levers that downstream modules (health, crime, population, ...) see scaled down when spending is cut."""
GROUPS = (("tax_income_low", "low", 0.4), ("tax_income_mid", "mid", 0.5), ("tax_income_high", "high", 0.1))


@dataclass(frozen=True)
class FiscalState:
    gdp_pc: float
    gap: float
    unemp: float
    part: float
    emissions_pc: float


@dataclass(frozen=True)
class Budget:
    revenue: float
    """% GDP, after calibration and the soft cap."""
    programs: float
    """Cuttable program spending, % GDP."""
    ui: float
    """Unemployment insurance, % GDP (automatic)."""
    parts: Mapping[str, float]


def lever_floats(levers: Mapping[str, LeverValue]) -> dict[str, float]:
    return {k: float(v) for k, v in levers.items() if not isinstance(v, str)}


def baseline_floats(baseline: Mapping[str, float]) -> dict[str, float]:
    n = len(LEVER_PREFIX)
    return {k[n:]: v for k, v in baseline.items() if k.startswith(LEVER_PREFIX)}


def _comp(p: ParamLookup, enforcement: float) -> float:
    return p["fiscal.comp_floor"] + p["fiscal.comp_gain"] * (1.0 - math.exp(-enforcement / p["fiscal.comp_scale"]))


def _relu(x: float) -> float:
    return max(0.0, 0.5 * (x + math.sqrt(x * x + 0.01) - 0.1))


def revenue_parts(lev: Mapping[str, float], base: Mapping[str, float], st: FiscalState, p: ParamLookup) -> dict[str, float]:
    """Revenue by source, fraction of GDP, before calibration."""
    comp = _comp(p, lev["tax_enforcement"]) / _comp(p, base["tax_enforcement"])
    pay, sales = lev["tax_payroll"] / 100.0, lev["tax_sales"] / 100.0
    pay0, sales0 = base["tax_payroll"] / 100.0, base["tax_sales"] / 100.0
    extra = p["fiscal.wedge_pay"] * pay + p["fiscal.wedge_sales"] * sales
    extra0 = p["fiscal.wedge_pay"] * pay0 + p["fiscal.wedge_sales"] * sales0
    shares = {"low": p["fiscal.share_low"], "mid": p["fiscal.share_mid"], "high": p["fiscal.share_high"]}
    out: dict[str, float] = {}
    inc, mid_factor = 0.0, 1.0
    for lever, g, frac in GROUPS:
        rate, rate0 = lev[lever] / 100.0, base[lever] / 100.0
        tau, tau0 = min(rate + extra, 0.97), min(rate0 + extra0, 0.97)
        elas = ((1.0 - tau) / (1.0 - tau0)) ** p[f"fiscal.eti_{g}"]
        mean_inc = shares[g] / frac * st.gdp_pc * p["fiscal.base_pers"] / p["fiscal.hh_per_cap"]
        ded = 1.0 - math.exp(-lev["tax_standard_deduction"] / mean_inc)
        ded0 = 1.0 - math.exp(-base["tax_standard_deduction"] / mean_inc)
        inc += rate * shares[g] * p["fiscal.base_pers"] * elas * (1.0 - ded) / (1.0 - ded0)
        if g == "mid":
            mid_factor = (1.0 - tau) / (1.0 - tau0)
    out["income"] = inc * comp * (1.0 + p["fiscal.cyc_inc"] * st.gap / 100.0)
    out["payroll"] = pay * p["fiscal.base_payroll"] * mid_factor ** p["fiscal.eps_payroll"] * comp * (1.0 + p["fiscal.cyc_pay"] * st.gap / 100.0)
    out["sales"] = sales * p["fiscal.base_sales"] * mid_factor ** p["fiscal.eps_sales"] * math.sqrt(comp) * (1.0 + p["fiscal.cyc_sales"] * st.gap / 100.0)
    c, c0 = lev["tax_corporate"] / 100.0, base["tax_corporate"] / 100.0
    out["corporate"] = (
        c * p["fiscal.base_corp"] * ((1.0 - c) / (1.0 - c0)) ** p["fiscal.eps_corp"] * comp * (1.0 + p["fiscal.cyc_corp"] * st.gap / 100.0)
    )
    g_, g0 = lev["tax_capital_gains"] / 100.0, base["tax_capital_gains"] / 100.0
    out["capital_gains"] = g_ * p["fiscal.base_cg"] * math.exp(-p["fiscal.cg_semi"] * (g_ - g0)) * comp * (1.0 + p["fiscal.cyc_cg"] * st.gap / 100.0)
    w, w0 = lev["tax_wealth"], base["tax_wealth"]
    out["wealth"] = w / 100.0 * p["fiscal.base_wealth"] * math.exp(-p["fiscal.wealth_semi"] * (w - w0)) * comp
    e, e0 = lev["tax_estate"] / 100.0, base["tax_estate"] / 100.0
    out["estate"] = e * p["fiscal.base_estate"] * math.exp(-p["fiscal.estate_semi"] * (e - e0)) * comp
    out["carbon"] = lev["tax_carbon"] * p["fiscal.carbon_cov"] * st.emissions_pc / st.gdp_pc
    return out


def _soft_ceiling(x: float, knee: float, cap: float) -> float:
    return x if x <= knee else knee + (cap - knee) * math.tanh((x - knee) / (cap - knee))


def spending_parts(lev: Mapping[str, float], base: Mapping[str, float], st: FiscalState, p: ParamLookup) -> dict[str, float]:
    """Spending by item, % GDP (excluding interest)."""
    out = {k: lev[k] for k in PCT_GDP_LEVERS}
    out["pension"] = lev["net_pension"] * (1.0 - p["fiscal.pension_private_offset"] * lev["net_pension_private_share"] / 100.0)
    out["ubi"] = 100.0 * lev["net_ubi"] * p["fiscal.adults_per_cap"] / st.gdp_pc
    out["child_credit"] = 100.0 * lev["tax_child_credit"] * p["fiscal.kids_per_cap"] * p["fiscal.child_credit_elig"] / st.gdp_pc
    out["paid_leave"] = 100.0 * p["fiscal.leave_take"] * lev["labor_paid_leave_weeks"] / 52.0 * p["fiscal.leave_repl"] * p["fiscal.labor_share"]
    out["voucher"] = p["fiscal.voucher_deadweight"] * lev["edu_k12_public_funding"] * lev["edu_school_choice"] / 100.0
    out["enforcement"] = p["fiscal.enf_cost"] * (lev["tax_enforcement"] - base["tax_enforcement"])
    presence = 1.0 - math.exp(-(lev["net_cash_welfare"] + lev["net_eitc"] + lev["health_public_spending"]) / p["fiscal.cyc_presence"])
    out["cyc_transfers"] = -p["fiscal.cyc_transfer"] * st.gap * presence
    return out


def ui_cost(lev: Mapping[str, float], st: FiscalState, p: ParamLookup) -> float:
    unemployed_pc = st.part / 100.0 * st.unemp / 100.0
    return 100.0 * lev["net_unemployment_insurance"] / 100.0 * p["fiscal.ui_coverage"] * unemployed_pc * p["fiscal.ui_wage"]


def compute_budget(
    lev: Mapping[str, float], base: Mapping[str, float], st: FiscalState, p: ParamLookup, calib: float = 1.0
) -> Budget:
    rp = revenue_parts(lev, base, st, p)
    rev = _soft_ceiling(100.0 * sum(rp.values()) * calib, p["fiscal.rev_knee"], p["fiscal.rev_cap"])
    sp = spending_parts(lev, base, st, p)
    return Budget(revenue=rev, programs=sum(sp.values()), ui=ui_cost(lev, st, p), parts={**rp, **sp})


def baseline_state(baseline: Mapping[str, float]) -> FiscalState:
    return FiscalState(
        gdp_pc=baseline["gdp_per_capita"], gap=baseline["output_gap"], unemp=baseline["unemployment"],
        part=baseline["participation"], emissions_pc=baseline["emissions"],
    )


def calibration(baseline: Mapping[str, float], p: ParamLookup) -> float:
    """Factor that makes the baseline levers reproduce baseline revenue exactly."""
    base = baseline_floats(baseline)
    raw = compute_budget(base, base, baseline_state(baseline), p).revenue
    return baseline["revenue"] / raw


def init(baseline: Mapping[str, float], params: ParamLookup) -> dict[str, float]:
    debt0, deficit0 = baseline["debt_to_gdp"], baseline["deficit"]
    nominal = params["macro.trend_growth"] + params["prices.target_ref"]
    return {
        "fiscal.rev_calib": calibration(baseline, params),
        "fiscal.avg_rate": baseline["interest_cost"] / debt0 * 100.0,
        "fiscal.def_ema": deficit0,
        "fiscal.crisis": 0.0,
        "fiscal.cut": 0.0,
        "fiscal.cut_core": 0.0,
        "fiscal.cut_other": 0.0,
        "fiscal.sfa": nominal / 100.0 * debt0 - deficit0,
    }


CORE_LEVERS = ("crime_police_spending", "crime_justice_spending")
"""Police and courts: cut last, and never by more than fiscal.core_cut_cap."""


def apply_service_cut(levers: Mapping[str, LeverValue], latent: Mapping[str, float]) -> dict[str, LeverValue]:
    """Levers as seen by downstream modules after the balanced-budget rule / debt-crisis austerity trims programs."""
    cut = latent.get("fiscal.cut", 0.0)
    core, other = latent.get("fiscal.cut_core", cut), latent.get("fiscal.cut_other", cut)
    if cut < 1e-4:
        return dict(levers)
    out = dict(levers)
    for k in CUT_LEVERS:
        out[k] = float(levers[k]) * (1.0 - (core if k in CORE_LEVERS else other))  # type: ignore[arg-type]
    return out


def step(ctx: ModuleContext) -> ModuleResult:
    p, lat, b = ctx.params, ctx.latent, ctx.baseline
    lev, base = lever_floats(ctx.levers), baseline_floats(b)
    st = FiscalState(
        gdp_pc=prev(ctx, "gdp_per_capita"), gap=prev(ctx, "output_gap"), unemp=prev(ctx, "unemployment"),
        part=prev(ctx, "participation"), emissions_pc=prev(ctx, "emissions"),
    )
    bud = compute_budget(lev, base, st, p, lat["fiscal.rev_calib"])
    ext_rev, ext_sp = ctx.shock("ext_revenue"), ctx.shock("ext_spending")
    if ext_rev:  # connected mode: tariff and immigrant tax revenue
        bud = replace(bud, revenue=bud.revenue + ext_rev)
    emergency = ctx.shock("emergency_spending")
    debt = prev(ctx, "debt_to_gdp")
    # interest actually paid is soft-capped at a share of revenue (beyond that the sovereign restructures)
    interest = _soft_ceiling(lat["fiscal.avg_rate"] * debt / 100.0, p["fiscal.int_knee"] * max(bud.revenue, 0.5), p["fiscal.int_cap"] * max(bud.revenue, 0.5))
    spend_pre = bud.programs + bud.ui + emergency + interest
    if ext_sp:  # connected mode: aid, enforcement, immigrant services
        spend_pre += ext_sp
    leak = p["fiscal.leak_frac"] * _relu(bud.revenue - spend_pre - p["fiscal.leak_threshold"])
    deficit_pre = spend_pre + leak - bud.revenue

    rule = ctx.num("gov_balanced_budget_rule") > 0.5
    need = _relu(deficit_pre - emergency) if rule else 0.0
    stress = max(lat["fiscal.crisis"], sigmoid((deficit_pre - p["fiscal.def_stress_center"]) / p["fiscal.def_stress_width"]))
    forced = stress * _relu(deficit_pre - p["fiscal.forced_deficit"])
    need = max(need, forced)
    core = min(sum(lev[k] for k in CORE_LEVERS), bud.programs)
    rest = bud.programs - core
    most = p["fiscal.cut_cap"] * rest + p["fiscal.core_cut_cap"] * core  # % GDP that can be cut at all
    cut_target = min(most, need) / bud.programs if bud.programs > 0.05 else 0.0
    a_cut = (1.0 - stress) * alpha(p["fiscal.tau_cut"]) + stress * alpha(p["fiscal.tau_forced"])
    cut = lat["fiscal.cut"] + (max(cut_target, 0.0) - lat["fiscal.cut"]) * a_cut

    cut_core = min(cut, p["fiscal.core_cut_cap"])
    cut_other = min(1.0, (cut * bud.programs - cut_core * core) / rest) if rest > 0.05 else cut

    spend = spend_pre + leak - cut * bud.programs
    deficit = spend - bud.revenue

    growth, pi = prev(ctx, "gdp_growth"), prev(ctx, "inflation")
    debt_new = debt + (deficit + lat["fiscal.sfa"] - (growth + pi) / 100.0 * debt) / 12.0
    avg_rate = adjust(lat["fiscal.avg_rate"], prev(ctx, "bond_rate"), p["fiscal.tau_maturity"])

    # sovereign stress: logistic in debt, normalised to zero at the baseline debt ratio
    z = lambda d: sigmoid((d - p["fiscal.crisis_debt"]) / p["fiscal.crisis_width"])  # noqa: E731
    s0 = z(b["debt_to_gdp"])
    crisis = adjust(lat["fiscal.crisis"], max(0.0, (z(debt_new) - s0) / (1.0 - s0)), p["fiscal.tau_crisis"])

    fw = ctx.cat("monetary_framework")
    credit = ctx.shock("credit") * (1.0 - p["macro.credit_reg_damp"] * (ctx.num("reg_finance") - bl(ctx, "reg_finance")) / 100.0)
    def_ema = adjust(lat["fiscal.def_ema"], deficit, p["fiscal.tau_def"])
    target = (
        b["bond_rate"]
        + p["fiscal.beta_policy"] * (prev(ctx, "policy_rate") - b["policy_rate"])
        + p["fiscal.beta_pi"] * (lat.get("prices.pi_exp", b["inflation"]) - b["inflation"])
        + p["fiscal.beta_debt"] * (debt_new - b["debt_to_gdp"])
        + p["fiscal.beta_deficit"] * (def_ema - b["deficit"])
        + p["fiscal.crisis_premium"] * crisis
        + p["fiscal.credit_bond"] * credit * p[f"prices.fw_{fw}_credit"]
    )
    bond = min(max(adjust(prev(ctx, "bond_rate"), max(target, 0.0), p["fiscal.tau_bond"]), 0.0), 29.5)

    return ModuleResult(
        metrics={
            "revenue": bud.revenue, "spending": spend, "deficit": deficit, "debt_to_gdp": debt_new,
            "interest_cost": interest, "bond_rate": bond,
        },
        latent={
            "fiscal.avg_rate": avg_rate, "fiscal.def_ema": def_ema, "fiscal.crisis": crisis, "fiscal.cut": cut,
            "fiscal.cut_core": cut_core, "fiscal.cut_other": cut_other,
        },
    )
