"""Labor module: unemployment, participation, job_growth, real_wage_index.

Unemployment = natural rate + Okun cyclical term + shock. The natural rate moves with the minimum-wage bite (wage
floor relative to the median wage; near zero effect at low bite, steeply convex at high bite), employment
protection, UI generosity (damped by work requirements), payroll tax, training/vocational spending, union strength
and occupational licensing. Participation responds to the net-of-tax return to work, UBI/welfare income effects,
the EITC, paid leave, childcare, pensions and the cycle. Real wages follow productivity (output per worker) plus
union and minimum-wage premia. Everything is relative to the baseline lever values.
"""

import math

from ...contracts.interfaces import ModuleContext, ModuleResult, ParamLookup
from ..util import adjust, bl, prev, ring_get, ring_init, sat, softcap

PREFIX = "labor.er"


def init(baseline: dict[str, float], params: ParamLookup) -> dict[str, float]:
    er0 = baseline["participation"] / 100.0 * (1.0 - baseline["unemployment"] / 100.0)
    lat = {"labor.u_nat": baseline["unemployment"], "labor.lw_dev": 0.0}
    lat.update(ring_init(PREFIX, {m: er0 for m in range(-11, 1)}))
    return lat


def _bite(ctx: ModuleContext, mw: float, rw_index: float) -> float:
    return mw / (ctx.params["labor.median_wage"] * rw_index / 100.0)


def _mw_u(ctx: ModuleContext, bite: float) -> float:
    p = ctx.params
    return softcap(p["labor.mw_u_ref"] * (bite / p["labor.mw_bite_ref"]) ** p["labor.mw_exp"], p["labor.mw_u_cap"])


def _mw_wage(ctx: ModuleContext, bite: float) -> float:
    p = ctx.params
    return p["labor.mw_wage_ref"] * (bite / p["labor.mw_bite_ref"]) ** p["labor.mw_wage_exp"]


def _ui_u(ctx: ModuleContext, repl: float, wr: float) -> float:
    return ctx.params["labor.ui_u"] * repl * (1.0 - repl / 200.0) * (1.0 - ctx.params["labor.ui_wr_damp"] * wr / 100.0)


def _natural_rate(ctx: ModuleContext, rw_index: float) -> float:
    p, n = ctx.params, ctx.num

    def d(k: str) -> float:
        return n(k) - bl(ctx, k)

    bite = _bite(ctx, n("minimum_wage"), rw_index)
    bite0 = _bite(ctx, bl(ctx, "minimum_wage"), 100.0)
    x = _mw_u(ctx, bite) - _mw_u(ctx, bite0)
    x += _ui_u(ctx, n("net_unemployment_insurance"), n("net_work_requirements"))
    x -= _ui_u(ctx, bl(ctx, "net_unemployment_insurance"), bl(ctx, "net_work_requirements"))
    x += p["labor.epl_u"] * d("labor_employment_protection")
    x += p["labor.payroll_u"] * d("tax_payroll")
    x += p["labor.union_u"] * d("labor_union_strength")
    x += p["labor.lic_u"] * d("reg_occupational_licensing")
    ts, vs = p["labor.train_scale"], p["labor.voc_scale"]
    x -= p["labor.train_u"] * (sat(n("labor_job_training"), ts) - sat(bl(ctx, "labor_job_training"), ts))
    x -= p["labor.voc_u"] * (sat(n("edu_vocational"), vs) - sat(bl(ctx, "edu_vocational"), vs))
    return max(ctx.baseline["unemployment"] + x, 1.5)


def _tax_wedge(ctx: ModuleContext, get) -> float:
    p = ctx.params
    return (
        p["labor.w_mid"] * get("tax_income_mid") + p["labor.w_low"] * get("tax_income_low") + p["labor.w_high"] * get("tax_income_high")
        + p["labor.w_pay"] * get("tax_payroll") + p["labor.w_sales"] * get("tax_sales")
    ) / 100.0


def _leave(ctx: ModuleContext, weeks: float) -> float:
    return ctx.params["labor.leave_part"] * weeks * max(1.0 - weeks / ctx.params["labor.leave_peak"], -0.5)


def _participation_target(ctx: ModuleContext, gap: float) -> float:
    p, n = ctx.params, ctx.num
    tau = min(_tax_wedge(ctx, n), 0.9)
    tau0 = _tax_wedge(ctx, lambda k: bl(ctx, k))
    x = p["labor.part_eps"] * ctx.baseline["participation"] * (math.log(1.0 - tau) - math.log(1.0 - tau0))
    x -= p["labor.ubi_part"] * (n("net_ubi") - bl(ctx, "net_ubi")) / 1000.0
    wr = n("net_work_requirements")
    welf = n("net_cash_welfare")
    welf0, wr0 = bl(ctx, "net_cash_welfare"), bl(ctx, "net_work_requirements")
    x -= p["labor.welf_part"] * (welf * (1.0 - p["labor.wr_damp"] * wr / 100.0) - welf0 * (1.0 - p["labor.wr_damp"] * wr0 / 100.0))
    x += p["labor.wr_part"] * (wr * welf / (welf + 0.5) - wr0 * welf0 / (welf0 + 0.5))
    x += p["labor.eitc_part"] * (sat(n("net_eitc"), 1.0) - sat(bl(ctx, "net_eitc"), 1.0))
    x += _leave(ctx, n("labor_paid_leave_weeks")) - _leave(ctx, bl(ctx, "labor_paid_leave_weeks"))
    cs = p["labor.cc_scale"]
    x += p["labor.cc_part"] * (sat(n("edu_early_childhood"), cs) - sat(bl(ctx, "edu_early_childhood"), cs))
    x -= p["labor.pension_part"] * (n("net_pension") - bl(ctx, "net_pension"))
    x += p["labor.part_cycle"] * gap
    return ctx.baseline["participation"] + softcap(x, 10.0)


def step(ctx: ModuleContext) -> ModuleResult:
    p, lat, b = ctx.params, ctx.latent, ctx.baseline
    gap = lat.get("macro.gap", prev(ctx, "output_gap"))
    rw_prev = prev(ctx, "real_wage_index")

    u_nat = adjust(lat["labor.u_nat"], _natural_rate(ctx, rw_prev), p["labor.tau_unat"])
    u_target = u_nat - p["labor.okun"] * gap + ctx.shock("unemployment")
    ext_ls = ctx.shock("ext_labor_supply")
    if ext_ls:  # connected mode: labor-force growth from net migration raises unemployment for a while
        u_target += p["external.labor_supply_u"] * ext_ls
    u = max(adjust(prev(ctx, "unemployment"), u_target, p["labor.tau_u"]), 1.0)
    part = adjust(prev(ctx, "participation"), _participation_target(ctx, gap), p["labor.tau_part"])

    er = part / 100.0 * (1.0 - u / 100.0)
    er0 = b["participation"] / 100.0 * (1.0 - b["unemployment"] / 100.0)
    job_growth = b["job_growth"] + 100.0 * math.log(er / ring_get(lat, PREFIX, ctx.month))

    # real wages: productivity per worker (detrended) + union and minimum-wage premia
    bite = _bite(ctx, ctx.num("minimum_wage"), rw_prev)
    bite0 = _bite(ctx, bl(ctx, "minimum_wage"), 100.0)
    target = lat.get("macro.ydev", 0.0) - math.log(er / er0)
    target += p["labor.union_wage"] * (ctx.num("labor_union_strength") - bl(ctx, "labor_union_strength"))
    target += _mw_wage(ctx, bite) - _mw_wage(ctx, bite0)
    lw = adjust(lat["labor.lw_dev"], target, p["labor.tau_w"])
    rw = 100.0 * math.exp(p["macro.trend_growth"] / 100.0 * ctx.month / 12.0 + lw)

    return ModuleResult(
        metrics={"unemployment": u, "participation": part, "job_growth": job_growth, "real_wage_index": rw},
        latent={"labor.u_nat": u_nat, "labor.lw_dev": lw, f"{PREFIX}{ctx.month % 12}": er},
    )
