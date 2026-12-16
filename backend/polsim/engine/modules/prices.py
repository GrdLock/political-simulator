"""Prices module: inflation, inflation_deviation, policy_rate, housing_cost_index.

Inflation = expected inflation + Phillips slope * output gap + shocks + noise. Expectations adapt toward the
framework's anchor with a credibility weight. The policy rate follows a Taylor-type rule whose coefficients depend on
the (categorical) monetary framework; frameworks differ in credibility, bias, inflation noise and how strongly they
respond to the cycle (so output stabilization). Housing costs follow a slowly adjusting supply index (zoning,
public investment, rent-control supply loss) and fast demand terms (income, interest rates, buyer subsidies).
"""

import math

from ...contracts.interfaces import ModuleContext, ModuleResult, ParamLookup
from ..util import adjust, bl, prev

FRAMEWORKS_USING_TARGET = ("taylor_independent", "dual_mandate_dovish", "strict_inflation_target")


def init(baseline: dict[str, float], params: ParamLookup) -> dict[str, float]:
    return {"prices.pi_exp": baseline["inflation"], "prices.lhs": 0.0, "prices.rcl": 0.0}


def _zoning(ctx: ModuleContext, z: float) -> float:
    return math.tanh((z - 50.0) / ctx.params["prices.zoning_scale"])


def _housing(ctx: ModuleContext, gap: float) -> tuple[float, float, float]:
    p, n, lat, b = ctx.params, ctx.num, ctx.latent, ctx.baseline
    z0 = bl(ctx, "housing_zoning_restriction")
    lhs_target = -p["prices.zoning_amp"] * (_zoning(ctx, n("housing_zoning_restriction")) - _zoning(ctx, z0))
    lhs = adjust(lat["prices.lhs"], lhs_target, p["prices.tau_hs"])
    lhs += p["prices.pub_inv"] * (n("housing_public_investment") - bl(ctx, "housing_public_investment")) / 12.0
    rc = n("housing_rent_control") - bl(ctx, "housing_rent_control")
    rcl = adjust(lat["prices.rcl"], p["prices.rc_loss"] * rc, p["prices.tau_rc"])
    x = -p["prices.hs_price_elast"] * (lhs - rcl) - p["prices.rc_short"] * rc
    x += p["prices.homebuyer"] * (n("housing_homebuyer_support") - bl(ctx, "housing_homebuyer_support"))
    ext_h = ctx.shock("ext_housing_demand")
    if ext_h:  # connected mode: housing demand from net migration (Saiz 2007)
        x += p["external.housing_elast"] * ext_h / 100.0
    x -= p["prices.rate_sens"] * (prev(ctx, "bond_rate") - b["bond_rate"])
    x += p["prices.income_el"] * lat.get("macro.ydev", 0.0) + p["prices.gap_el"] * gap
    h = b["housing_cost_index"] * math.exp(adjust(math.log(prev(ctx, "housing_cost_index") / b["housing_cost_index"]), x, p["prices.tau_hp"]))
    return h, lhs, rcl


def step(ctx: ModuleContext) -> ModuleResult:
    p, lat = ctx.params, ctx.latent
    fw = ctx.cat("monetary_framework")

    def f(name: str) -> float:
        return p[f"prices.fw_{fw}_{name}"]

    gap = lat.get("macro.gap", prev(ctx, "output_gap"))
    crisis = lat.get("fiscal.crisis", 0.0)
    pi_prev = prev(ctx, "inflation")

    target = ctx.num("monetary_inflation_target") if fw in FRAMEWORKS_USING_TARGET else p["prices.target_ref"]
    anchor = target + f("bias")
    cred = f("cred") * (1.0 - p["prices.cred_crisis"] * crisis)
    pi_exp = adjust(lat["prices.pi_exp"], cred * anchor + (1.0 - cred) * pi_prev, p["prices.tau_exp"])

    eps = float(ctx.rng("prices_infl").standard_normal())
    raw = pi_exp + p["prices.phillips"] * gap + ctx.shock("inflation") + p["prices.infl_noise"] * f("noise") * eps
    pi = min(max(adjust(pi_prev, raw, p["prices.tau_pi"]), -7.5), 26.5)

    istar = p["macro.r_star"] + pi + f("phi_pi") * (pi - anchor) + f("phi_y") * gap
    rate = min(max(adjust(prev(ctx, "policy_rate"), istar, p["prices.tau_rate"]), 0.0), 29.0)

    h, lhs, rcl = _housing(ctx, gap)
    return ModuleResult(
        metrics={
            "inflation": pi,
            "inflation_deviation": abs(pi - p["prices.target_ref"]),
            "policy_rate": rate,
            "housing_cost_index": h,
        },
        latent={"prices.pi_exp": pi_exp, "prices.lhs": lhs, "prices.rcl": rcl},
    )
