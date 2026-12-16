"""Freedom module: civil_liberties and economic_freedom (both 0-100).

CIVIL LIBERTIES RUBRIC (modelled on Freedom House, Freedom in the World components; weights are index points for a
full 0-100 move of the lever, all explicit parameters in data/parameters/freedom.yaml):
  speech 22, privacy 12, anti-discrimination 10 (reduced by broad religious exemptions), religious exercise 8,
  police oversight 8, sentencing severity 6 and incarceration 8 per ln unit, drug regime (+-3), gun rights 3
  (a liberty component with a small weight), voting access 6, voter ID (small access cost and small integrity gain),
  transparency 8, campaign limits (inverted U: political equality a*x versus speech restriction b*x^2).
  Component responses are concave (steep near zero, flat near the top), so the last increments of protection are
  worth less. Abortion policy is deliberately excluded (D-009): it is value-contested and not scored here.
  A component that matters to voters of each party is included; gun rights and religious exercise sit beside
  speech, privacy, anti-discrimination and voting access. No component is free: the benefits of regulating guns,
  campaign money or ID show up in the crime module or in this index's other components.

ECONOMIC FREEDOM RUBRIC (modelled on the Fraser Institute's Economic Freedom of the World areas, each capped by tanh):
  1 size of government: spending share, tax rates (income by bracket, corporate, payroll, sales, capital gains,
    estate, wealth, carbon) and subsidies; 2 legal system and property rights: courts funding, civil-liberties link;
  3 sound money: inflation deviation, inflation target, monetary framework; 4 regulation: labor (union, protection,
    minimum wage, paid leave, safety), business (burden, licensing, consumer, environment, finance, antitrust), credit,
    zoning, rent and price controls, regulatory sunset; health model and insurance mandate as freedom to contract.
"""

import math

from ...contracts.interfaces import ModuleContext, ModuleResult, ParamLookup
from ._social import (
    base_num,
    cat_offset,
    clamp_metric,
    concave01,
    dlin,
    dsat,
    ldev,
    mdev,
    metric,
    relax,
)

M = "freedom"


def init(baseline: dict[str, float], params: ParamLookup) -> dict[str, float]:
    return {}


def _civil_components(ctx: ModuleContext, v: dict[str, float]) -> float:
    """Sum of lever-driven civil-liberties components for lever values v (numeric; booleans as 0/1)."""

    def p(name: str) -> float:
        return ctx.params[f"{M}.{name}"]

    c = lambda k: concave01(v[k] / 100.0)  # noqa: E731
    rel = v["lib_religious_exemptions"] / 100.0
    camp = v["gov_campaign_finance_limits"] / 100.0
    return (
        p("cl_speech") * c("lib_speech_protection")
        + p("cl_privacy") * c("lib_privacy_protection")
        + p("cl_antidisc") * c("lib_antidiscrimination") * (1.0 - p("cl_exemption_conflict") * rel)
        + p("cl_religion") * c("lib_religious_exemptions")
        + p("cl_oversight") * c("crime_police_oversight")
        + p("cl_sentencing") * concave01(1.0 - v["crime_sentencing_severity"] / 100.0)
        - p("cl_guns") * v["gun_restriction"] / 100.0
        + p("cl_voting") * c("lib_voting_access")
        + v["lib_voter_id"] * (p("cl_voter_id_access") + p("cl_voter_id_integrity"))
        + p("cl_transparency") * c("gov_transparency")
        + p("cl_campaign_a") * camp
        - p("cl_campaign_b") * camp**2
    )


_CIVIL_LEVERS = (
    "lib_speech_protection", "lib_privacy_protection", "lib_antidiscrimination", "lib_religious_exemptions",
    "crime_police_oversight", "crime_sentencing_severity", "gun_restriction", "lib_voting_access", "lib_voter_id",
    "gov_transparency", "gov_campaign_finance_limits",
)  # fmt: skip


def step(ctx: ModuleContext) -> ModuleResult:
    def p(name: str) -> float:
        return ctx.params[f"{M}.{name}"]

    b = ctx.baseline
    cur = {k: ctx.num(k) for k in _CIVIL_LEVERS}
    base = {k: base_num(k) for k in _CIVIL_LEVERS}
    cl_target = (
        b["civil_liberties"]
        + _civil_components(ctx, cur)
        - _civil_components(ctx, base)
        + cat_offset(ctx, "drug_policy", "cl_drug", M)
        - p("cl_incarceration") * ldev(ctx, "incarceration_rate")
    )
    civil = clamp_metric("civil_liberties", relax(metric(ctx, "civil_liberties"), cl_target, p("tau_civil")))

    size = (
        p("ef_spending") * mdev(ctx, "spending")
        + p("ef_tax_income_low") * dlin(ctx, "tax_income_low")
        + p("ef_tax_income_mid") * dlin(ctx, "tax_income_mid")
        + p("ef_tax_income_high") * dlin(ctx, "tax_income_high")
        + p("ef_tax_corporate") * dlin(ctx, "tax_corporate")
        + p("ef_tax_payroll") * dlin(ctx, "tax_payroll")
        + p("ef_tax_sales") * dlin(ctx, "tax_sales")
        + p("ef_tax_capital_gains") * dlin(ctx, "tax_capital_gains")
        + p("ef_tax_estate") * dlin(ctx, "tax_estate")
        + p("ef_tax_wealth") * dlin(ctx, "tax_wealth")
        + p("ef_tax_carbon") * dlin(ctx, "tax_carbon")
        + p("ef_business_subsidies") * dlin(ctx, "spend_business_subsidies")
    )
    legal = p("ef_courts") * dsat(ctx, "crime_justice_spending", p("ef_courts_scale")) + p("ef_cl_link") * (
        civil - b["civil_liberties"]
    )
    money = (
        p("ef_inflation") * mdev(ctx, "inflation_deviation")
        + p("ef_inflation_target") * dlin(ctx, "monetary_inflation_target")
        + cat_offset(ctx, "monetary_framework", "ef_money", M)
    )
    health_model_fx = cat_offset(ctx, "health_model", "ef_health", M)
    mandate = p("ef_mandate") * dlin(ctx, "health_insurance_mandate")
    sunset = p("ef_sunset") * dlin(ctx, "gov_regulatory_sunset")
    reg = (
        p("ef_bizreg") * dlin(ctx, "reg_business_burden")
        + p("ef_licensing") * dlin(ctx, "reg_occupational_licensing")
        + p("ef_union") * dlin(ctx, "labor_union_strength")
        + p("ef_employment_protection") * dlin(ctx, "labor_employment_protection")
        + p("ef_minimum_wage") * dlin(ctx, "minimum_wage")
        + p("ef_paid_leave") * dlin(ctx, "labor_paid_leave_weeks")
        + p("ef_workplace_safety") * dlin(ctx, "labor_workplace_safety")
        + p("ef_finance") * dlin(ctx, "reg_finance")
        + p("ef_antitrust") * dlin(ctx, "reg_antitrust")
        + p("ef_consumer_protection") * dlin(ctx, "reg_consumer_protection")
        + p("ef_env_regulation") * dlin(ctx, "env_regulation")
        + p("ef_zoning") * dlin(ctx, "housing_zoning_restriction")
        + p("ef_rent_control") * dlin(ctx, "housing_rent_control")
        + p("ef_price_controls") * dlin(ctx, "health_price_controls")
        + sunset
    )

    def cap(x: float, c: float) -> float:
        return c * math.tanh(x / c)

    ef_target = (
        b["economic_freedom"]
        + cap(size, p("ef_size_cap"))
        + cap(legal, p("ef_legal_cap"))
        + money
        + cap(reg + health_model_fx + mandate, p("ef_reg_cap"))
    )
    economic = clamp_metric("economic_freedom", relax(metric(ctx, "economic_freedom"), ef_target, p("tau_economic")))
    return ModuleResult(metrics={"civil_liberties": civil, "economic_freedom": economic}, latent={})
