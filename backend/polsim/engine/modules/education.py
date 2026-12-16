"""Education module: education_quality, education_attainment, mobility.

Quality responds to K-12 funding (diminishing returns; Jackson-Johnson-Persico vs Hanushek disagreement is carried in
the parameter range), early childhood spending (Heckman vs the fade-out literature) and child poverty. School choice
has a small, uncertain effect and only matters when public K-12 funding exists to follow the student.
Attainment is slow (tau about 9 years): funding, higher-ed subsidy, vocational education, median income, quality.
Mobility falls with inequality, housing cost, poverty and occupational licensing, and rises with attainment, quality
and early childhood. Higher-ed subsidies and vocational funding carry no free lunch: gains saturate and the
attainment term is the only channel, so costs show up in the fiscal module.
"""

import math

from ...contracts.interfaces import ModuleContext, ModuleResult, ParamLookup
from ._social import base_num, clamp_metric, dlin, dsat, mdev, relax, trend_dev

M = "education"
OWN = ("education_quality", "education_attainment", "mobility")


def init(baseline: dict[str, float], params: ParamLookup) -> dict[str, float]:
    return {}


def _choice_effect(choice: float, k12: float, scale: float) -> float:
    return (choice / 100.0) * math.tanh(max(k12, 0.0) / scale)


def step(ctx: ModuleContext) -> ModuleResult:
    def p(name: str) -> float:
        return ctx.params[f"{M}.{name}"]

    b = ctx.baseline
    k12 = dsat(ctx, "edu_k12_public_funding", p("k12_scale"))
    ec = dsat(ctx, "edu_early_childhood", p("ec_scale"))
    hied = dsat(ctx, "edu_higher_ed_subsidy", p("hied_scale"))
    voc = dsat(ctx, "edu_vocational", p("voc_scale"))
    gate = p("choice_gate_scale")
    choice = _choice_effect(ctx.num("edu_school_choice"), ctx.num("edu_k12_public_funding"), gate) - _choice_effect(
        base_num("edu_school_choice"), base_num("edu_k12_public_funding"), gate
    )

    q_target = (
        b["education_quality"]
        + p("k12_gain") * k12
        + p("choice_quality") * choice
        + p("ec_quality_gain") * ec
        - p("poverty_quality") * mdev(ctx, "poverty_rate")
    )
    quality = relax(ctx.prev.get("education_quality", b["education_quality"]), q_target, p("tau_quality"))
    quality = clamp_metric("education_quality", quality)

    income_dev = trend_dev(ctx, "median_income", p("trend_growth"))
    a_target = (
        b["education_attainment"]
        + p("att_k12") * k12
        + p("choice_attainment") * choice
        + p("hied_gain") * hied
        + p("voc_gain") * voc
        + p("income_attainment") * income_dev
        + p("quality_attainment") * (quality - b["education_quality"])
    )
    attainment = relax(ctx.prev.get("education_attainment", b["education_attainment"]), a_target, p("tau_attainment"))
    attainment = clamp_metric("education_attainment", attainment)

    m_target = (
        b["mobility"]
        + p("mob_attainment") * (attainment - b["education_attainment"])
        + p("mob_quality") * (quality - b["education_quality"])
        + p("ec_mobility") * ec
        - p("mob_gini") * mdev(ctx, "gini")
        - p("mob_poverty") * mdev(ctx, "poverty_rate")
        - p("mob_housing") * mdev(ctx, "housing_cost_index")
        - p("mob_licensing") * dlin(ctx, "reg_occupational_licensing")
    )
    mobility = relax(ctx.prev.get("mobility", b["mobility"]), m_target, p("tau_mobility"))
    mobility = clamp_metric("mobility", mobility)

    return ModuleResult(
        metrics={"education_quality": quality, "education_attainment": attainment, "mobility": mobility}, latent={}
    )
