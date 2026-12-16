"""Environment module: emissions (t CO2 per capita) and environmental_quality (0-100).

Emissions: ln deviation from the baseline path =
  gdp_elasticity * ln(GDP per capita / baseline growth path)            (scale effect; Stern 2004)
  - carbon price response (diminishing; Metcalf & Stock 2020, EMF-32)
  - clean-energy subsidies (diminishing; Bistline et al. 2023)
  + fossil development support, - regulation, - infrastructure (transit, grid)
  - nuclear stock (slow lag: 10-15 year build times, IEA 2019).
The exogenous efficiency improvement is constructed to offset baseline GDP growth exactly
(efficiency trend = gdp_elasticity * trend_growth), so the baseline is flat and only deviations from the baseline
growth path or from baseline levers move emissions. Costs of abatement (GDP, prices, fiscal) are in the other modules.
Environmental quality: regulation (Clean Air Act evidence), conservation, emissions (co-pollutants), infrastructure,
fossil development (local pollution), activity above trend, minus the environment shock.
"""

import math

from ...contracts.interfaces import ModuleContext, ModuleResult, ParamLookup
from ._social import clamp_metric, dsat, metric, relax, trend_dev

M = "environment"
NUC = "environment.nuclear_stock"
Q = "environment.quality_stock"


def init(baseline: dict[str, float], params: ParamLookup) -> dict[str, float]:
    return {NUC: 0.0, Q: baseline["environmental_quality"]}


def step(ctx: ModuleContext) -> ModuleResult:
    def p(name: str) -> float:
        return ctx.params[f"{M}.{name}"]

    b = ctx.baseline
    gdp_dev = trend_dev(ctx, "gdp_per_capita", p("trend_growth"))
    nuc_target = -p("nuclear_gain") * dsat(ctx, "energy_nuclear_support", p("nuclear_scale"))
    nuc = relax(ctx.latent.get(NUC, 0.0), nuc_target, p("tau_nuclear"))

    e_target = (
        p("gdp_elasticity") * gdp_dev
        - p("carbon_gain") * dsat(ctx, "tax_carbon", p("carbon_scale"))
        - p("clean_gain") * dsat(ctx, "energy_clean_subsidy", p("clean_scale"))
        + p("fossil_gain") * dsat(ctx, "energy_fossil_support", p("fossil_scale"))
        - p("reg_gain") * dsat(ctx, "env_regulation", p("reg_scale"))
        - p("infra_gain") * dsat(ctx, "spend_infrastructure", p("infra_scale"))
        + nuc
    )
    e_dev = math.log(max(metric(ctx, "emissions"), 1e-6) / b["emissions"])
    emissions = clamp_metric("emissions", b["emissions"] * math.exp(relax(e_dev, e_target, p("tau_emissions"))))

    q_target = (
        b["environmental_quality"]
        + p("q_reg") * dsat(ctx, "env_regulation", p("q_reg_scale"))
        + p("q_cons") * dsat(ctx, "env_conservation", p("q_cons_scale"))
        - p("q_emis") * math.log(emissions / b["emissions"])
        + p("q_infra") * dsat(ctx, "spend_infrastructure", p("q_infra_scale"))
        - p("q_fossil") * dsat(ctx, "energy_fossil_support", p("q_fossil_scale"))
        - p("q_gdp") * gdp_dev
    )
    stock = relax(ctx.latent.get(Q, b["environmental_quality"]), q_target, p("tau_quality"))
    # the environment shock is a direct subtraction while active; the unshocked stock is held in latent state
    quality = clamp_metric("environmental_quality", stock - ctx.shock("environment"))
    return ModuleResult(metrics={"emissions": emissions, "environmental_quality": quality}, latent={NUC: nuc, Q: stock})
