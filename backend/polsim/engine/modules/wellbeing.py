"""Wellbeing module: life_satisfaction (0-10).

World Happiness Report style regression (Helliwell et al., Table 2.1): log income, healthy life expectancy, social
support (proxied by poverty and the safety net, with diminishing returns), freedom (civil and economic), trust, and a
generosity proxy, plus Di Tella-MacCulloch-Oswald penalties for unemployment and inflation, and smaller terms for
housing cost, paid leave, violent crime and environmental quality. Everything is a deviation from baseline, and income
is measured against the baseline growth path (hedonic adaptation to trend growth is assumed). Partial adjustment tau
about 1.5 years reflects incomplete adaptation to change.
"""

from ...contracts.interfaces import ModuleContext, ModuleResult, ParamLookup
from ._social import base_num, clamp_metric, dsat, mdev, metric, relax, sat, trend_dev

M = "wellbeing"


def init(baseline: dict[str, float], params: ParamLookup) -> dict[str, float]:
    return {}


def _support(ctx: ModuleContext, ubi: float, cash: float, eitc: float, pension: float, ui: float) -> float:
    return cash + eitc + 0.5 * pension + 0.4 * ui / 90.0 + 2.0 * ubi / 15000.0


def step(ctx: ModuleContext) -> ModuleResult:
    def p(name: str) -> float:
        return ctx.params[f"{M}.{name}"]

    b = ctx.baseline
    scale = p("support_scale")
    cur = _support(
        ctx, ctx.num("net_ubi"), ctx.num("net_cash_welfare"), ctx.num("net_eitc"), ctx.num("net_pension"),
        ctx.num("net_unemployment_insurance"),
    )  # fmt: skip
    base = _support(
        ctx, base_num("net_ubi"), base_num("net_cash_welfare"), base_num("net_eitc"), base_num("net_pension"),
        base_num("net_unemployment_insurance"),
    )  # fmt: skip
    income = trend_dev(ctx, "median_income", p("trend_growth"))
    target = (
        b["life_satisfaction"]
        + p("income") * income
        + p("generosity") * income
        + p("health") * mdev(ctx, "life_expectancy")
        - p("poverty") * mdev(ctx, "poverty_rate")
        + p("support") * (sat(cur, scale) - sat(base, scale))
        + p("freedom_civil") * mdev(ctx, "civil_liberties")
        + p("freedom_economic") * mdev(ctx, "economic_freedom")
        + p("trust") * mdev(ctx, "trust_in_government")
        - p("unemployment") * mdev(ctx, "unemployment")
        - p("inflation") * mdev(ctx, "inflation_deviation")
        - p("housing") * mdev(ctx, "housing_cost_index")
        + p("leave") * dsat(ctx, "labor_paid_leave_weeks", p("leave_scale"))
        - p("violence") * mdev(ctx, "violent_crime")
        + p("environment") * mdev(ctx, "environmental_quality")
    )
    ls = clamp_metric("life_satisfaction", relax(metric(ctx, "life_satisfaction"), target, p("tau_ls")))
    return ModuleResult(metrics={"life_satisfaction": ls}, latent={})
