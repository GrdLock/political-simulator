"""Crime module: violent_crime, property_crime, incarceration_rate, recidivism.

Violent and property crime are log-linear in drivers (deviation from baseline):
- Economic conditions: unemployment (Raphael & Winter-Ebmer 2001), poverty (Hsieh & Pugh 1993), inequality (Kelly 2000).
- Policing: elasticities -0.34 (violent) and -0.17 (property) to police spending (Chalfin & McCrary 2018).
- Punishment: certainty (courts and police) matters more than severity (Nagin 2013). Severity acts through
  incapacitation with strong diminishing returns (Johnson & Raphael 2012; Roodman 2017) and a small criminogenic
  recidivism cost (Nagin, Cullen & Jonson 2009), so very harsh sentencing carries costs and a floor of benefit.
- Rehabilitation lowers recidivism (Davis et al. 2013), which feeds back into crime with a lag.
- Guns: modest, uncertain elasticity (RAND Gun Policy in America); the range includes null and perverse effects.
- Drug regime: small, uncertain offsets on crime; larger and better documented offsets on incarceration (BJS).
- Education attainment lowers crime (Lochner & Moretti 2004).
Incarceration follows sentencing, drug regime, crime, police arrests and recidivism; recidivism follows rehabilitation,
severity, unemployment, drug treatment, education and poverty.
"""

import math

from ...contracts.interfaces import ModuleContext, ModuleResult, ParamLookup
from ._social import cat_offset, clamp_metric, dlin, dlog, dsat, mdev, metric, relax

M = "crime"


def init(baseline: dict[str, float], params: ParamLookup) -> dict[str, float]:
    return {}


def _ln_adjust(ctx: ModuleContext, key: str, target_dev: float, tau: float) -> float:
    base = ctx.baseline[key]
    dev = math.log(max(metric(ctx, key), 1e-6) / base)
    return clamp_metric(key, base * math.exp(relax(dev, target_dev, tau)))


def step(ctx: ModuleContext) -> ModuleResult:
    def p(name: str) -> float:
        return ctx.params[f"{M}.{name}"]

    b = ctx.baseline
    unemp, pov, gini = mdev(ctx, "unemployment"), mdev(ctx, "poverty_rate"), mdev(ctx, "gini")
    police, justice = dlog(ctx, "crime_police_spending"), dlog(ctx, "crime_justice_spending")
    sev_inc = dsat(ctx, "crime_sentencing_severity", p("incap_scale"))
    gun = dsat(ctx, "gun_restriction", p("gun_scale"))
    treat = dsat(ctx, "drug_treatment_funding", p("treat_scale"))
    recid_dev = mdev(ctx, "recidivism")
    edu = mdev(ctx, "education_attainment")
    oversight = dlin(ctx, "crime_police_oversight")

    v_target = (
        p("v_unemp") * unemp
        + p("v_poverty") * pov
        + p("v_gini") * gini
        + p("v_police") * police
        + p("v_justice") * justice
        - p("incap_v") * sev_inc
        + p("police_oversight_v") * oversight
        + p("gun_v") * gun
        + p("recid_v") * recid_dev
        + p("edu_v") * edu
        + p("treat_v") * treat
        + cat_offset(ctx, "drug_policy", "drug_v", M)
        + ctx.shock("crime") / 100.0
    )
    p_target = (
        p("p_unemp") * unemp
        + p("p_poverty") * pov
        + p("p_gini") * gini
        + p("p_police") * police
        + p("p_justice") * justice
        - p("incap_p") * sev_inc
        + p("gun_p") * gun
        + p("recid_p") * recid_dev
        + p("edu_p") * edu
        + p("treat_p") * treat
        + cat_offset(ctx, "drug_policy", "drug_p", M)
        + ctx.shock("crime") / 100.0
    )
    violent = _ln_adjust(ctx, "violent_crime", v_target, p("tau_crime"))
    prop = _ln_adjust(ctx, "property_crime", p_target, p("tau_crime"))

    i_target = (
        p("inc_severity") * dsat(ctx, "crime_sentencing_severity", p("inc_severity_scale"))
        + cat_offset(ctx, "drug_policy", "inc_drug", M)
        + p("inc_violent_crime") * math.log(violent / b["violent_crime"])
        + p("inc_property_crime") * math.log(prop / b["property_crime"])
        + p("inc_police") * police
        + p("inc_justice") * justice
        + p("inc_rehab") * dlin(ctx, "crime_rehabilitation")
        + p("inc_recidivism") * recid_dev
    )
    incarceration = _ln_adjust(ctx, "incarceration_rate", i_target, p("tau_incarceration"))

    r_target = (
        b["recidivism"]
        + p("rec_rehab") * dsat(ctx, "crime_rehabilitation", p("rec_rehab_scale"))
        + p("rec_severity") * dsat(ctx, "crime_sentencing_severity", p("rec_severity_scale"))
        + p("rec_unemp") * unemp
        + p("rec_treat") * dsat(ctx, "drug_treatment_funding", p("rec_treat_scale"))
        + p("rec_edu") * edu
        + p("rec_poverty") * pov
        + cat_offset(ctx, "drug_policy", "rec_drug", M)
    )
    recidivism = clamp_metric("recidivism", relax(metric(ctx, "recidivism"), r_target, p("tau_recidivism")))

    return ModuleResult(
        metrics={
            "violent_crime": violent,
            "property_crime": prop,
            "incarceration_rate": incarceration,
            "recidivism": recidivism,
        },
        latent={},
    )
