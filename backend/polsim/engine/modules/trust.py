"""Trust module: trust_in_government and approval.

Both respond to (a) change in outcomes relative to a 12-24 month memory (exponential reference held in latent state:
income growth above trend, unemployment, inflation, violent crime, services) and (b) level deviations from the baseline.
The reference converges to constant conditions, so approval and trust settle at the level the drivers imply and cannot
drift without bound; summed drivers are squashed by tanh. Approval also has small honeymoon and fatigue terms over each
four-year term and small effects of governance signals (shutdown, gridlock, laws). Trust adds transparency (small,
mixed evidence) and is shifted down by the trust shock outright while the shock is active.
Services are the mean of health outcomes and education quality deviations in units of their normalization scale.
"""

import math

from ...contracts.interfaces import ModuleContext, ModuleResult, ParamLookup
from ._social import clamp_metric, dsat, ldev, mdev, metric, relax, sat, trend_dev

M = "trust"
REF_INC, REF_UNEMP, REF_INFL, REF_CRIME, REF_SERV, TRUST = (
    "trust.ref_income", "trust.ref_unemployment", "trust.ref_inflation", "trust.ref_crime", "trust.ref_services",
    "trust.trust_stock",
)  # fmt: skip


def init(baseline: dict[str, float], params: ParamLookup) -> dict[str, float]:
    return {
        REF_INC: 0.0,
        REF_UNEMP: baseline["unemployment"],
        REF_INFL: baseline["inflation"],
        REF_CRIME: 0.0,
        REF_SERV: 0.0,
        TRUST: baseline["trust_in_government"],
    }


def _services(ctx: ModuleContext) -> float:
    return 0.5 * mdev(ctx, "health_outcomes") / 20.0 + 0.5 * mdev(ctx, "education_quality") / 25.0


def step(ctx: ModuleContext) -> ModuleResult:
    def p(name: str) -> float:
        return ctx.params[f"{M}.{name}"]

    b = ctx.baseline
    lat = ctx.latent
    income = trend_dev(ctx, "median_income", p("trend_growth"))
    unemp = metric(ctx, "unemployment")
    infl = metric(ctx, "inflation")
    crime = ldev(ctx, "violent_crime")
    serv = _services(ctx)

    d_inc = income - lat.get(REF_INC, 0.0)
    d_unemp = unemp - lat.get(REF_UNEMP, b["unemployment"])
    d_infl = infl - lat.get(REF_INFL, b["inflation"])
    d_crime = crime - lat.get(REF_CRIME, 0.0)
    d_serv = serv - lat.get(REF_SERV, 0.0)
    infl_dev = mdev(ctx, "inflation_deviation")
    unemp_dev = mdev(ctx, "unemployment")
    g = ctx.governance
    gs = p("gov_scale")
    died = sat(float(g.bills_died_12m), gs)
    laws = sat(float(g.laws_enacted_12m), gs)
    squash = p("squash")

    t_sum = (
        p("t_income_change") * d_inc
        - p("t_unemp_change") * d_unemp
        - p("t_infl_change") * d_infl
        - p("t_crime_change") * d_crime
        + p("t_services_change") * d_serv
        + p("t_income_level") * income
        - p("t_unemp_level") * unemp_dev
        - p("t_infl_level") * infl_dev
        - p("t_crime_level") * crime
        + p("t_services_level") * serv
        + p("t_transparency") * dsat(ctx, "gov_transparency", p("t_transparency_scale"))
        - p("t_gridlock") * died
        - (p("t_shutdown") if g.shutdown_active else 0.0)
    )
    t_target = b["trust_in_government"] + squash * math.tanh(t_sum / squash)
    stock = relax(lat.get(TRUST, b["trust_in_government"]), t_target, p("tau_trust"))
    trust = clamp_metric("trust_in_government", stock - ctx.shock("trust"))

    phase = (ctx.month - 1) % int(p("term_months"))
    honey = p("honeymoon") * math.exp(-phase / p("honeymoon_decay_months")) - p("fatigue") * phase / p("term_months")
    a_sum = (
        p("a_income_change") * d_inc
        - p("a_unemp_change") * d_unemp
        - p("a_infl_change") * d_infl
        - p("a_crime_change") * d_crime
        + p("a_services_change") * d_serv
        + p("a_income_level") * income
        - p("a_unemp_level") * unemp_dev
        - p("a_infl_level") * infl_dev
        - p("a_crime_level") * crime
        + p("a_services_level") * serv
        + honey
        - p("a_gridlock") * died
        + p("a_laws") * laws
        - (p("a_shutdown") if g.shutdown_active else 0.0)
    )
    a_target = b["approval"] + squash * math.tanh(a_sum / squash)
    approval = clamp_metric("approval", relax(metric(ctx, "approval"), a_target, p("tau_approval")))

    new_ref = {
        REF_INC: relax(lat.get(REF_INC, 0.0), income, p("tau_ref")),
        REF_UNEMP: relax(lat.get(REF_UNEMP, b["unemployment"]), unemp, p("tau_ref")),
        REF_INFL: relax(lat.get(REF_INFL, b["inflation"]), infl, p("tau_ref")),
        REF_CRIME: relax(lat.get(REF_CRIME, 0.0), crime, p("tau_ref")),
        REF_SERV: relax(lat.get(REF_SERV, 0.0), serv, p("tau_ref")),
    }
    return ModuleResult(
        metrics={"trust_in_government": trust, "approval": approval}, latent={**new_ref, TRUST: stock}
    )
