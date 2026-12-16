"""Macro module: gdp_per_capita, gdp_growth, output_gap, tfp_index, business_formation.

Output per capita is Cobb-Douglas, Y/N = A * (K/N)^alpha * (L/N)^(1-alpha). Written in capital-output form,
ln y = ln y0 + g*t + [ln A + alpha * ln(K/Y)] / (1-alpha) + ln(labor input), so the baseline path grows at the
trend rate and only deviations from baseline levers move the level.

* TFP level: targets built from education, public R&D, the infrastructure stock, regulation (hump-shaped),
  rule of law, energy cost, antitrust (hump-shaped); partial adjustment with a multi-year lag.
* Capital-output ratio: user cost of capital (effective tax on capital, rates incl. crowding out by debt/deficits),
  financial regulation (hump), pay-as-you-go pensions (Feldstein), capital destruction shocks.
* Actual output = potential * (1 + gap). The gap mean-reverts and is pushed by the fiscal impulse (change in the
  primary deficit), the monetary stance (real rate vs neutral), shocks, credit stress and a sovereign-debt crisis.
"""

import math

from ...contracts.interfaces import ModuleContext, ModuleResult, ParamLookup
from ..util import adjust, bl, hump, prev, ring_get, ring_init, sat, softcap

GDP0_KEY = "gdp_per_capita"
PREFIX = "macro.ly"


def init(baseline: dict[str, float], params: ParamLookup) -> dict[str, float]:
    g = params["macro.trend_growth"] / 100.0
    lat = {
        "macro.log_a": 0.0,
        "macro.log_ky": 0.0,
        "macro.gap": baseline["output_gap"],
        "macro.infra_stock": baseline["lever.spend_infrastructure"] / params["macro.infra_depr"],
        "macro.pd_ema": baseline["deficit"] - baseline["interest_cost"],
        "macro.ydev": 0.0,
    }
    lat.update(ring_init(PREFIX, {m: g * m / 12.0 for m in range(-11, 1)}))
    return lat


def _tfp_target(ctx: ModuleContext, infra_stock: float) -> float:
    p, n = ctx.params, ctx.num
    b = ctx.baseline
    t = p["macro.tfp_edu_att"] * (prev(ctx, "education_attainment") - b["education_attainment"]) / 10.0
    t += p["macro.tfp_edu_q"] * (prev(ctx, "education_quality") - b["education_quality"]) / 10.0
    rs = p["macro.rnd_scale"]
    t += p["macro.tfp_rnd"] * rs * (sat(n("spend_rnd"), rs) - sat(bl(ctx, "spend_rnd"), rs))
    stock0 = bl(ctx, "spend_infrastructure") / p["macro.infra_depr"]
    t += p["macro.tfp_infra"] * math.log(max(infra_stock, 0.5) / max(stock0, 0.5))
    # regulation: hump-shaped (some rules are productive, heavy burdens are not)
    t += hump(n("reg_business_burden"), bl(ctx, "reg_business_burden"), p["macro.reg_opt"], p["macro.reg_cost"])
    t -= p["macro.lic_cost"] * (n("reg_occupational_licensing") - bl(ctx, "reg_occupational_licensing"))
    t += hump(n("labor_employment_protection"), bl(ctx, "labor_employment_protection"), p["macro.epl_opt"], p["macro.epl_cost"])
    t += hump(n("reg_antitrust"), bl(ctx, "reg_antitrust"), p["macro.antitrust_opt"], p["macro.antitrust_cost"], 60.0)
    # rule of law
    cs = p["macro.law_courts_scale"]

    def law_idx(courts: float, transp: float) -> float:
        return p["macro.law_courts_w"] * sat(courts, cs) + (1 - p["macro.law_courts_w"]) * transp / 100.0

    t += p["macro.law_k"] * (
        law_idx(n("crime_justice_spending"), n("gov_transparency"))
        - law_idx(bl(ctx, "crime_justice_spending"), bl(ctx, "gov_transparency"))
    )
    # energy cost and misc distortions
    t -= p["macro.carbon_cost"] * (n("tax_carbon") - bl(ctx, "tax_carbon"))
    t -= p["macro.env_reg_cost"] * (n("env_regulation") - bl(ctx, "env_regulation"))
    t -= p["macro.subsidy_cost"] * (n("spend_business_subsidies") - bl(ctx, "spend_business_subsidies"))
    t += p["macro.sunset_gain"] * (n("gov_regulatory_sunset") - bl(ctx, "gov_regulatory_sunset"))
    return softcap(t, 0.35)


def _capital_tax(ctx: ModuleContext, lev: dict[str, float]) -> float:
    p = ctx.params
    return (
        p["macro.k_w_corp"] * lev["tax_corporate"] / 100.0
        + p["macro.k_w_cg"] * lev["tax_capital_gains"] / 100.0
        + p["macro.k_w_wealth"] * lev["tax_wealth"] / 100.0
        + p["macro.k_w_estate"] * lev["tax_estate"] / 100.0
    )


def _kappa_target(ctx: ModuleContext) -> float:
    p, n = ctx.params, ctx.num
    cur = {k: n(k) for k in ("tax_corporate", "tax_capital_gains", "tax_wealth", "tax_estate")}
    base = {k: bl(ctx, k) for k in cur}
    tau, tau0 = min(_capital_tax(ctx, cur), 0.9), _capital_tax(ctx, base)
    t = p["macro.k_user_cost"] * (math.log(1.0 - tau) - math.log(1.0 - tau0))
    t -= p["macro.k_rate"] * (prev(ctx, "bond_rate") - ctx.baseline["bond_rate"])
    t += hump(n("reg_finance"), bl(ctx, "reg_finance"), p["macro.finreg_opt"], p["macro.finreg_cost"])
    pens = n("net_pension") * (1.0 - p["macro.k_pension_priv"] * n("net_pension_private_share") / 100.0)
    pens0 = bl(ctx, "net_pension") * (1.0 - p["macro.k_pension_priv"] * bl(ctx, "net_pension_private_share") / 100.0)
    t -= p["macro.k_pension"] * (pens - pens0)
    return softcap(t, 0.35)


def _gap_target(ctx: ModuleContext, pd_ema: float) -> float:
    p, n = ctx.params, ctx.num
    fw = ctx.cat("monetary_framework")
    pd = prev(ctx, "deficit") - prev(ctx, "interest_cost")
    t = p["macro.fiscal_gain"] * softcap(pd - pd_ema, p["macro.impulse_cap"])
    real_rate = prev(ctx, "policy_rate") - prev(ctx, "inflation")
    t -= p["macro.mon_sens"] * (real_rate - p["macro.r_star"])
    t += ctx.shock("demand") * p[f"prices.fw_{fw}_demand"]
    credit = ctx.shock("credit") * (1.0 - p["macro.credit_reg_damp"] * (n("reg_finance") - bl(ctx, "reg_finance")) / 100.0)
    t -= p["macro.credit_gap"] * credit * p[f"prices.fw_{fw}_credit"]
    t -= p["macro.crisis_drag"] * ctx.latent.get("fiscal.crisis", 0.0)
    return t


def _business_formation(ctx: ModuleContext, gap: float) -> float:
    p, n = ctx.params, ctx.num

    def d(k: str) -> float:
        return n(k) - bl(ctx, k)

    x = (
        -p["macro.bf_corp"] * d("tax_corporate")
        - p["macro.bf_inc_high"] * d("tax_income_high")
        - p["macro.bf_inc_mid"] * d("tax_income_mid")
        - p["macro.bf_reg"] * d("reg_business_burden")
        - p["macro.bf_lic"] * d("reg_occupational_licensing")
        - p["macro.bf_finreg"] * d("reg_finance")
        - p["macro.bf_rate"] * (prev(ctx, "bond_rate") - ctx.baseline["bond_rate"])
        + p["macro.bf_cover"] * (prev(ctx, "coverage_rate") - ctx.baseline["coverage_rate"])
        + p["macro.bf_gap"] * gap
        + p["macro.bf_tfp"] * ctx.shock("tfp")
        - p["macro.bf_credit"] * ctx.shock("credit")
    )
    return ctx.baseline["business_formation"] * math.exp(softcap(x, 1.0))


def step(ctx: ModuleContext) -> ModuleResult:
    p, lat, b = ctx.params, ctx.latent, ctx.baseline
    a_cap = p["macro.alpha"]
    t_years = ctx.month / 12.0
    g_pc = p["macro.trend_growth"] / 100.0

    # infrastructure stock (public capital), % GDP-years
    infra = lat["macro.infra_stock"]
    infra += (ctx.num("spend_infrastructure") - p["macro.infra_depr"] * infra) / 12.0
    infra = max(infra, 0.0)

    log_a = adjust(lat["macro.log_a"], _tfp_target(ctx, infra), p["macro.tau_tfp"])
    log_ky = adjust(lat["macro.log_ky"], _kappa_target(ctx), p["macro.tau_k"])
    log_ky -= ctx.shock("capital_destruction") / 100.0 / 12.0

    # labor input per capita: participation x (1 - natural unemployment), relative to baseline
    u_nat = lat.get("labor.u_nat", b["unemployment"])
    lrel = (prev(ctx, "participation") / b["participation"]) * (100.0 - u_nat) / (100.0 - b["unemployment"])

    ln_a_total = g_pc * (1.0 - a_cap) * t_years + log_a + ctx.shock("tfp") / 100.0
    ln_pot = math.log(b[GDP0_KEY]) + (ln_a_total + a_cap * log_ky) / (1.0 - a_cap) + softcap(math.log(max(lrel, 0.05)), 0.10)
    trend = math.log(b[GDP0_KEY]) + g_pc * t_years

    # output gap
    pd_ema = lat["macro.pd_ema"]
    rho = math.exp(-1.0 / (12.0 * p["macro.tau_gap"]))
    eps = float(ctx.rng("macro_gap").standard_normal())
    gap = rho * lat["macro.gap"] + (1.0 - rho) * _gap_target(ctx, pd_ema) + p["macro.gap_noise"] * eps
    gap = 8.0 * math.tanh(gap / 8.0) if gap > 0 else 10.0 * math.tanh(gap / 10.0)
    pd_ema = adjust(pd_ema, prev(ctx, "deficit") - prev(ctx, "interest_cost"), p["macro.tau_pd"])

    ln_y = ln_pot + math.log1p(gap / 100.0)
    gdp = math.exp(ln_y)
    lag = ring_get(lat, PREFIX, ctx.month)
    growth = 100.0 * (ln_y - math.log(b[GDP0_KEY]) - lag)
    tfp_index = b["tfp_index"] * math.exp(log_a + ctx.shock("tfp") / 100.0)  # detrended: 100 at baseline
    bf_target = _business_formation(ctx, gap)
    bf = prev(ctx, "business_formation")
    bf = math.exp(adjust(math.log(bf), math.log(bf_target), p["macro.bf_tau"]))

    latent = {
        "macro.log_a": log_a,
        "macro.log_ky": log_ky,
        "macro.gap": gap,
        "macro.infra_stock": infra,
        "macro.pd_ema": pd_ema,
        "macro.ydev": ln_y - trend,
        f"{PREFIX}{ctx.month % 12}": ln_y - math.log(b[GDP0_KEY]),
    }
    return ModuleResult(
        metrics={
            "gdp_per_capita": gdp,
            "gdp_growth": growth,
            "output_gap": gap,
            "tfp_index": tfp_index,
            "business_formation": bf,
        },
        latent=latent,
    )
