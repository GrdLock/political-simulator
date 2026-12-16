"""Health module: coverage_rate, health_cost_per_capita, health_outcomes, life_expectancy.

Trade-offs represented (no model is free):
- Coverage depends on the system model and on public spending adequacy g = 1 - exp(-k * spend / spend_needed).
  Single payer reaches the highest coverage but, if underfunded, rations by waiting time (outcome and life-expectancy
  penalty; OECD waiting-time evidence). Mandates and pre-existing protection raise coverage, but guaranteed issue without
  a mandate or subsidies causes adverse selection (Cutler & Reber 1998).
- Cost per capita: administrative overhead and monopsony prices fall with public models (Himmelstein et al.; Anderson
  et al.), but more coverage raises utilization (RAND HIE; Oregon experiment: ~25% higher spending for the covered).
  Cost sharing / HSA designs lower spending about 5-30% (RAND HIE; Buntin et al.) at the price of forgone valuable
  care among the poor and sick (Brot-Goldberg et al. 2017). Price controls cut cost but build a long-lag innovation
  deficit that lowers life expectancy decades later (Cockburn et al.; CBO 2021). Supply liberalization cuts cost
  (Cutler et al. 2010) with ambiguous safety effects.
- Life expectancy: coverage effects are modest (Card, Dobkin & Maestas; Oregon null), income/poverty/environment/
  violence/prevention matter (Preston curve; Chetty et al. 2016; Pope et al. 2009).
Level of cost follows the baseline 1.6%/yr growth path through its GDP elasticity (deviation is held in logs).
"""

import math

from ...contracts.interfaces import ModuleContext, ModuleResult, ParamLookup
from ._social import (
    base_num,
    cat_offset,
    clamp_metric,
    dsat,
    lever_base,
    mdev,
    metric,
    relax,
    trend_dev,
    trend_ref,
)

M = "health"
LE_KEY = "health.le_dev"
INNOV_KEY = "health.innovation_drag"
COST_KEY = "health.cost_dev"


def init(baseline: dict[str, float], params: ParamLookup) -> dict[str, float]:
    return {LE_KEY: 0.0, INNOV_KEY: 0.0, COST_KEY: 0.0}


def _coverage(ctx: ModuleContext, model: str, spend: float, mandate: float, pre: float) -> tuple[float, float, float]:
    def p(name: str) -> float:
        return ctx.params[f"{M}.{name}"]

    x = max(spend, 0.0) / p(f"req_{model}")
    g = 1.0 - math.exp(-p("adequacy_shape") * x)
    fl, ce = p(f"floor_{model}"), p(f"ceil_{model}")
    cov = fl + (ce - fl) * g
    if model != "single_payer":
        cov += mandate * p("mandate_gain") * (1.0 - p("mandate_saturation") * g)
    cov += pre * (p("pre_gain") - p("pre_adverse") * (1.0 - mandate) * (1.0 - g))
    return cov, g, x


def step(ctx: ModuleContext) -> ModuleResult:
    def p(name: str) -> float:
        return ctx.params[f"{M}.{name}"]

    b = ctx.baseline
    model = ctx.cat("health_model")
    spend = ctx.num("health_public_spending")
    mandate = ctx.num("health_insurance_mandate")
    pre = ctx.num("health_preexisting_protection")
    cov_now, g, x = _coverage(ctx, model, spend, mandate, pre)
    cov_base, _, _ = _coverage(
        ctx,
        str(lever_base("health_model")),
        base_num("health_public_spending"),
        base_num("health_insurance_mandate"),
        base_num("health_preexisting_protection"),
    )
    g_unemp = 1.0 - g
    cov_target = (
        b["coverage_rate"]
        + (cov_now - cov_base)
        + p("income_coverage") * trend_dev(ctx, "median_income", p("trend_growth"))
        - p("unemp_coverage") * g_unemp * mdev(ctx, "unemployment")
    )
    coverage = clamp_metric(
        "coverage_rate", relax(metric(ctx, "coverage_rate"), min(cov_target, 99.0), p("tau_coverage"))
    )
    dcov = coverage - b["coverage_rate"]

    # ---- cost per capita (deviation from the baseline growth path, in logs)
    pc = dsat(ctx, "health_price_controls", p("price_control_scale"))
    sup = dsat(ctx, "health_supply_liberalization", p("supply_scale"))
    hsa = float(model == "hsa_centric") - float(str(lever_base("health_model")) == "hsa_centric")
    adverse = pre * (1.0 - mandate) * (1.0 - g)
    dev_target = (
        cat_offset(ctx, "health_model", "admin", M)
        + cat_offset(ctx, "health_model", "price", M)
        + hsa * p("cost_hsa_level")
        + p("util_per_coverage_pp") * dcov
        - p("price_control_gain") * pc
        - p("supply_gain") * sup
        + p("gdp_cost_elasticity") * trend_dev(ctx, "gdp_per_capita", p("trend_growth"))
        + p("pre_cost") * adverse
    )
    dev_new = relax(ctx.latent.get(COST_KEY, 0.0), dev_target, p("tau_cost"))
    shock_pct = max(ctx.shock("health_cost"), -90.0)  # direct percent addition while the shock is active
    cost = clamp_metric(
        "health_cost_per_capita",
        trend_ref(ctx, "health_cost_per_capita", p("trend_growth")) * math.exp(dev_new) * (1.0 + shock_pct / 100.0),
    )

    # ---- life expectancy deviation stock (years)
    innov_target = p("innovation_drag") * dsat(ctx, "health_price_controls", p("innovation_scale"))
    innov = relax(ctx.latent.get(INNOV_KEY, 0.0), innov_target, p("tau_innovation"))
    shortfall = max(0.0, 1.0 - x) if model == "single_payer" else 0.0
    drug = cat_offset(ctx, "drug_policy", "drug_le", M)
    le_target = (
        p("cov_le") * dcov
        + p("prevention_gain") * dsat(ctx, "public_health_prevention", p("prevention_scale"))
        + p("income_le") * trend_dev(ctx, "median_income", p("trend_growth"))
        - p("poverty_le") * mdev(ctx, "poverty_rate")
        - p("violence_le") * mdev(ctx, "violent_crime")
        + p("env_le") * mdev(ctx, "environmental_quality")
        + p("safety_le") * dsat(ctx, "labor_workplace_safety", p("safety_scale"))
        + drug
        + p("treatment_gain") * dsat(ctx, "drug_treatment_funding", p("treatment_scale"))
        + innov
        + p("supply_le") * sup
        - p("sp_wait_le") * shortfall
        + hsa * p("hsa_le")
    )
    le_dev = relax(ctx.latent.get(LE_KEY, 0.0), le_target, p("tau_le"))
    mort = ctx.shock("mortality")
    life_exp = clamp_metric("life_expectancy", b["life_expectancy"] + le_dev - mort)

    out_target = (
        b["health_outcomes"]
        + p("out_per_year") * (le_dev - mort)
        + p("cov_outcomes") * dcov
        - p("sp_wait_outcomes") * shortfall
    )
    outcomes = clamp_metric("health_outcomes", relax(metric(ctx, "health_outcomes"), out_target, p("tau_outcomes")))

    return ModuleResult(
        metrics={
            "coverage_rate": coverage,
            "health_cost_per_capita": cost,
            "life_expectancy": life_exp,
            "health_outcomes": outcomes,
        },
        latent={LE_KEY: le_dev, INNOV_KEY: innov, COST_KEY: dev_new},
    )
