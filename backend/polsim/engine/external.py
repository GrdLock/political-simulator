"""Connected world mode: trade, migration and an outside world `W`. Implements `ExternalModel` (contracts.interfaces).

The module couples R, D and L BEFORE they step. Its results reach each country's engine only as extra intensities on the
shock channels (`demand`, `tfp`, `inflation`, `ext_revenue`, `ext_spending`, `ext_labor_supply`, `ext_low_skill_wage`,
`ext_housing_demand`) and as the connected-only metrics, so the engine never sees another country and isolated mode is
bit-identical to a build without this file. Everything is measured relative to the baseline: with baseline levers and no
shocks every country has exports = imports = 12% of GDP, zero net migration, and all channels are zero.

TRADE. Armington/CES import demand (equivalently structural gravity with multilateral resistance). Importer j spends the
share s_jk on goods of origin k, s_jk ~ s0_jk * (p_k * c_kj)^(-eps), where c_kj is the bilateral trade cost (importer's
tariff plus partners' retaliatory barriers, non-tariff barriers lowered by agreements of BOTH sides, domestic-preference
rules, political relations) and p_k a real exchange rate. Exports of k to j are s_jk times j's absorption (size = population x
income, cyclical elasticity > 1 so partners' output gaps move demand). W is a large aggregate with its own demand cycle
and a goods/energy price cycle (seeded, one stream shared by all countries). Baseline shares: each country sells 12% of GDP
abroad, half to W and a quarter to each other country; all pair flows balance, so the baseline is stationary.
Real exchange rates close net-export gaps with a multi-year half-life, so balances cannot explode.
Retaliation rule (identical for all): every partner, W included, raises its effective barrier on a country's goods by
`retaliation_rate` times that country's tariff increase above baseline, with a lag; tariff cuts draw no reciprocity.

Effects by channel (all relative to baseline): demand = export multiplier x (exports - baseline) - import leakage x
(imports - baseline); tfp = ACR gains-from-trade formula plus a variety/competition term plus skilled-immigrant innovation;
inflation = pass-through of the tariff and world prices into the price level (rate of change); ext_revenue = tariff
revenue plus immigrants' taxes; ext_spending = aid, enforcement, immigrants' benefits.

MIGRATION. Annual bilateral flows among R, D, L, W. Desired inflow to j = baseline x sum over origins of origin weight x
origin size x exp(pull), pull driven by gaps (destination minus origin) in median income, unemployment, life
satisfaction, violent crime, freedom (civil and economic equally weighted), housing cost and relations. Legal admissions are
a smooth minimum of desired inflow and the admissions cap; a share of the excess leaks in as unauthorized entry, the
share falling with enforcement with diminishing returns (exponential), and enforcement costs money. No party-specific term.
Baseline gross inflow (about 3.5 per 1,000 a year) equals gross outflow, so net migration is zero at baseline.
`arrival_rows` (population.model) picks the micro-simulation rows replaced by arrivals; the monthly arrivals by origin
are the `migrants` of the flows into a country divided by its population.

Known gap: there is no crime channel, so immigration's crime effect (near zero in mainstream estimates: Light & Miller 2018;
Ousey & Kubrin 2018; NASEM 2017) is not modeled.
"""

import math

from ..config import StaticData
from ..contracts.common import COUNTRIES, CountryId
from ..contracts.interfaces import CountryEconomy, ParamLookup
from ..contracts.world import BilateralFlow, ExternalState, RunConfig, Shock
from ..population.model import arrival_rows

__all__ = ["ExternalModel", "arrival_rows", "merge_channels", "world_env"]

NODES = ("R", "D", "L", "W")
CHANNELS = (
    "demand", "tfp", "inflation", "ext_revenue", "ext_spending", "ext_labor_supply", "ext_low_skill_wage",
    "ext_housing_demand",
)
GROUPS = ("hi", "mid", "low")
TRADE_LEVERS = ("trade_tariff", "trade_agreements", "trade_domestic_preference")


def _fs(xs) -> float:  # type: ignore[no-untyped-def]
    """Exactly rounded sum: independent of the order of countries, which keeps label permutations exact."""
    return math.fsum(xs)


def _alpha(tau: float) -> float:
    return 1.0 - math.exp(-1.0 / (12.0 * tau))


def _adj(x: float, target: float, tau: float) -> float:
    return x + (target - x) * _alpha(tau)


def _soft(x: float, cap: float) -> float:
    return cap * math.tanh(x / cap)


def pair_key(a: str, b: str) -> str:
    return "-".join(sorted((a, b)))


def world_env(s: Shock, month: int) -> float:
    """Same envelope as engine.pipeline.shock_intensity (ramp over the first 20%, then linear decay)."""
    if s.duration_months <= 0 or not s.start_month <= month < s.start_month + s.duration_months:
        return 0.0
    u = (month - s.start_month + 0.5) / s.duration_months
    return u / 0.2 if u < 0.2 else (1.0 - u) / 0.8


def merge_channels(shocks: dict[str, float], channels: dict[str, float]) -> dict[str, float]:
    out = dict(shocks)
    for k, v in channels.items():
        out[k] = out.get(k, 0.0) + v
    return out


def _mix(p: ParamLookup, skill: float) -> dict[str, float]:
    """Skill mix of arrivals: share with a bachelor's degree or more, middle, and no high school diploma."""
    s = skill / 100.0
    hi = p["external.mix_hi_base"] + p["external.mix_hi_slope"] * s
    low = p["external.mix_low_base"] + p["external.mix_low_slope"] * (1.0 - s)
    return {"hi": hi, "mid": 1.0 - hi - low, "low": low}


class ExternalModel:
    """engine.external.ExternalModel(static, params). Pure and deterministic."""

    def __init__(self, static: StaticData, params: ParamLookup):
        self.static, self.p = static, params
        b = static.baseline_metrics
        self.b = b
        bl = static.baseline_levers
        self.lev0 = {k: float(bl[k]) for k in bl if not isinstance(bl[k], str)}
        self.g = params["macro.trend_growth"] / 100.0
        p = params
        self.pop0, self.gdp0 = b["population_millions"], b["gdp_per_capita"]
        self.y0 = self.pop0 * self.gdp0 / 1000.0  # billions of baseline dollars
        self.yw0 = p["external.w_gdp_ratio"] * self.y0
        self.m0f = b["imports_gdp"] / 100.0
        self.r0 = b["foreign_relations"] / 100.0
        self.eps = p["external.trade_elasticity"]
        sw = p["external.share_to_world"]
        c = self.m0f * (1.0 - sw) / 2.0
        w = self.m0f * sw
        ratio = p["external.w_gdp_ratio"]
        self.s0: dict[str, dict[str, float]] = {}
        for j in COUNTRIES:
            row = {k: c for k in COUNTRIES if k != j}
            row["W"] = w
            row[j] = 1.0 - self.m0f
            self.s0[j] = row
        ww = w / ratio
        self.s0["W"] = {**{k: ww for k in COUNTRIES}, "W": 1.0 - 3.0 * ww}
        # baseline migration: gross inflow = admitted + leakage
        self.q0 = p["external.inflow_per_1000"] * self.pop0
        cap0 = self.lev0["imm_admissions"] / 100.0 * self.pop0 * 1000.0
        a0 = self._softmin(self.q0, cap0)
        self.leak0 = self._leak_share(self.lev0["imm_border_enforcement"]) * (self.q0 - a0)
        self.in0 = a0 + self.leak0
        self.mix0 = _mix(p, self.lev0["imm_skill_priority"])

    # ------------------------------------------------------------------ small pieces
    def _softmin(self, q: float, cap: float) -> float:
        if cap <= 0.0:
            return 0.0
        k = self.p["external.softmin_k"]
        return q * cap / (q**k + cap**k) ** (1.0 / k)

    def _leak_share(self, enforcement: float) -> float:
        p = self.p
        return p["external.leak_max"] * math.exp(-enforcement / p["external.enforcement_scale"])

    def _benefit_factor(self, access: float) -> float:
        return min(0.5 + 0.5 * access / self.lev0["imm_benefit_access"], 3.0)

    # ------------------------------------------------------------------ init
    def init(self, config: RunConfig) -> ExternalState:  # noqa: ARG002
        lat: dict[str, float] = {}
        for i in COUNTRIES:
            for j in NODES:
                if j != i:
                    lat[f"ret.{j}>{i}"] = 0.0
            lat[f"rer.{i}"] = lat[f"tfp.{i}"] = lat[f"lvl.{i}"] = lat[f"lw.{i}"] = lat[f"unauth.{i}"] = 0.0
            for g in GROUPS:
                lat[f"imm.{i}.{g}.n"] = lat[f"imm.{i}.{g}.m"] = 0.0
        for k in NODES:
            for j in NODES:
                if k != j:
                    lat[f"cost.{k}>{j}"] = lat[f"pull.{k}>{j}"] = 0.0
        rel = {pair_key(a, b): self.r0 for a in NODES for b in NODES if a < b}
        return ExternalState(month=0, relations=rel, latent=lat)

    # ------------------------------------------------------------------ step
    def step(
        self, state: ExternalState, economies: dict[CountryId, CountryEconomy], schedule: list[Shock], month: int,
        seed: int,
    ) -> tuple[ExternalState, dict[CountryId, dict[str, float]], dict[CountryId, dict[str, float]]]:
        from ..common.rng import rng_for

        p, b, g = self.p, self.b, self.g
        L, new = state.latent, dict(state.latent)
        t = (month - 1) / 12.0
        eps = self.eps

        def lat(key: str) -> float:
            return L.get(key, 0.0)

        # ---- world events and the outside world's cycles
        env = {k: 0.0 for k in ("slump", "spike", "conflict", "refugee")}
        names = {"global_slump": "slump", "energy_price_spike": "spike", "foreign_conflict": "conflict", "war": "conflict",
                 "refugee_crisis": "refugee"}
        for s in schedule:
            if s.type in names:
                env[names[s.type]] += s.severity * world_env(s, month)
        rho_d, rho_p = math.exp(-1.0 / (12.0 * p["external.w_gap_tau"])), math.exp(-1.0 / (12.0 * p["external.w_price_tau"]))
        eps_d = float(rng_for(seed, "external.world_demand", month).standard_normal())
        eps_p = float(rng_for(seed, "external.world_price", month).standard_normal())
        gw_target = env["slump"] * p["external.slump_w_gap"] + env["spike"] * p["external.spike_w_gap"] + env["conflict"] * p["external.conflict_w_gap"]
        gp_target = env["spike"] * p["external.spike_price"] + env["conflict"] * p["external.conflict_price"]
        gw = rho_d * state.world_demand_gap + (1 - rho_d) * gw_target + p["external.w_gap_sd"] * math.sqrt(1 - rho_d**2) * eps_d
        gpr = rho_p * state.world_price_gap + (1 - rho_p) * gp_target + p["external.w_price_sd"] * math.sqrt(1 - rho_p**2) * eps_p
        push = p["external.refugee_push"] * env["refugee"]

        # ---- country data
        D: dict[str, dict[str, float]] = {}
        for c in COUNTRIES:
            e = economies[c]
            m = e.metrics

            def mv(k: str, m: dict[str, float] = m) -> float:
                return m.get(k, b[k])

            popr = mv("population_millions") / self.pop0
            gdpr = mv("gdp_per_capita") / (self.gdp0 * math.exp(g * t))
            lv = e.levers
            D[c] = {
                "pop": mv("population_millions"), "popr": popr, "yact": popr * gdpr, "absorb": popr * gdpr ** p["external.cycle_elasticity"],
                "inc": mv("median_income") / (b["median_income"] * math.exp(g * t)), "u": mv("unemployment"),
                "ls": mv("life_satisfaction"), "crime": mv("violent_crime"),
                "free": 0.5 * (mv("civil_liberties") + mv("economic_freedom")), "h": mv("housing_cost_index"),
                **{k: float(lv[k]) for k in (*TRADE_LEVERS, "imm_admissions", "imm_skill_priority", "imm_border_enforcement",
                                             "imm_legal_status_path", "imm_benefit_access", "fp_foreign_aid", "fp_engagement")},  # type: ignore[arg-type]
            }
        lv0 = self.lev0
        D["W"] = {
            "pop": self.pop0, "popr": 1.0, "yact": 1.0,
            "absorb": math.exp(p["external.cycle_elasticity"] * math.log1p(gw / 100.0) + (p["external.w_trend_growth"] / 100.0 - g) * t),
            "inc": 1.0, "u": b["unemployment"] - p["external.w_okun"] * gw, "ls": b["life_satisfaction"], "crime": b["violent_crime"],
            "free": 0.5 * (b["civil_liberties"] + b["economic_freedom"]), "h": b["housing_cost_index"],
            **{k: lv0[k] for k in (*TRADE_LEVERS, "imm_admissions", "imm_skill_priority", "imm_border_enforcement",
                                    "imm_legal_status_path", "imm_benefit_access", "fp_foreign_aid", "fp_engagement")},
        }
        tau0, agr0, pref0 = lv0["trade_tariff"], lv0["trade_agreements"], lv0["trade_domestic_preference"]

        # ---- retaliation: partners raise barriers on a country's goods after that country's tariff increase
        ret: dict[tuple[str, str], float] = {}
        for i in COUNTRIES:
            tgt = p["external.retaliation_rate"] * max(D[i]["trade_tariff"] - tau0, 0.0)
            for j in NODES:
                if j != i:
                    key = f"ret.{j}>{i}"
                    new[key] = ret[(j, i)] = _adj(lat(key), tgt, p["external.tau_retaliation"])

        # ---- bilateral trade costs (log deviation from baseline), with sluggish adjustment
        cost: dict[tuple[str, str], float] = {}
        for k in NODES:
            for j in NODES:
                if k == j:
                    continue
                tj = D[j]["trade_tariff"] + ret.get((j, k), 0.0)
                x = math.log((100.0 + tj) / (100.0 + tau0))
                x -= p["external.ntb_agreements"] * ((D[k]["trade_agreements"] + D[j]["trade_agreements"]) / 2.0 - agr0) / 100.0
                x += p["external.dom_pref_cost"] * (0.7 * (D[j]["trade_domestic_preference"] - pref0) + 0.3 * (D[k]["trade_domestic_preference"] - pref0)) / 100.0
                x -= p["external.rel_trade_cost"] * (state.relations.get(pair_key(k, j), self.r0) - self.r0)
                key = f"cost.{k}>{j}"
                new[key] = cost[(k, j)] = _adj(lat(key), x, p["external.tau_trade"])

        def shares(imp: str, rer: dict[str, float]) -> dict[str, float]:
            w = {imp: self.s0[imp][imp] * math.exp(-eps * rer[imp])}
            for k in NODES:
                if k != imp:
                    w[k] = self.s0[imp][k] * math.exp(-eps * (rer[k] + cost[(k, imp)]))
            tot = _fs(w.values())
            return {k: v / tot for k, v in w.items()}

        rer = {c: lat(f"rer.{c}") for c in COUNTRIES} | {"W": 0.0}
        sh = {j: shares(j, rer) for j in NODES}
        size = {c: D[c]["absorb"] * self.y0 for c in COUNTRIES} | {"W": D["W"]["absorb"] * self.yw0}
        X = {(k, j): sh[j][k] * size[j] for j in NODES for k in NODES if k != j}  # exports of k to j, billions
        exp_bn = {i: _fs(X[(i, j)] for j in NODES if j != i) for i in COUNTRIES}
        imp_bn = {i: _fs(X[(k, i)] for k in NODES if k != i) for i in COUNTRIES}
        yact = {c: D[c]["yact"] * self.y0 for c in COUNTRIES}
        ex = {c: 100.0 * exp_bn[c] / yact[c] for c in COUNTRIES}
        im = {c: 100.0 * imp_bn[c] / yact[c] for c in COUNTRIES}
        policy_sh = {c: shares(c, {k: 0.0 for k in NODES}) for c in COUNTRIES}

        # ---- migration
        w_share = p["external.w_origin_share"]
        attrs = D

        def pull_target(i: str, j: str) -> float:
            a, d = attrs[i], attrs[j]
            x = p["external.beta_income"] * (math.log(d["inc"]) - math.log(a["inc"]))
            x += p["external.beta_unemployment"] * (a["u"] - d["u"])
            x += p["external.beta_life_sat"] * (d["ls"] - a["ls"])
            x += p["external.beta_crime"] * (math.log(a["crime"]) - math.log(d["crime"]))
            x += p["external.beta_freedom"] * (d["free"] - a["free"])
            x += p["external.beta_housing"] * (math.log(a["h"]) - math.log(d["h"]))
            x += p["external.beta_relations"] * (state.relations.get(pair_key(i, j), self.r0) - self.r0)
            x += p["external.beta_path"] * (d["imm_legal_status_path"] - lv0["imm_legal_status_path"])
            x += p["external.beta_benefits"] * (d["imm_benefit_access"] - lv0["imm_benefit_access"])
            if i == "W":
                x += math.log1p(push)
            return _soft(x, p["external.pull_cap"])

        pull: dict[tuple[str, str], float] = {}
        for i in NODES:
            for j in NODES:
                if i != j:
                    key = f"pull.{i}>{j}"
                    new[key] = pull[(i, j)] = _adj(lat(key), pull_target(i, j), p["external.tau_migration"])
        mig: dict[tuple[str, str], float] = {}
        leak: dict[str, float] = {}
        for j in COUNTRIES:
            d = {i: (w_share if i == "W" else (1.0 - w_share) / 2.0) * D[i]["popr"] * math.exp(pull[(i, j)]) for i in NODES if i != j}
            tot = _fs(d.values())
            q = self.q0 * D[j]["popr"] * tot
            adm = self._softmin(q, D[j]["imm_admissions"] / 100.0 * D[j]["pop"] * 1000.0)
            leak[j] = self._leak_share(D[j]["imm_border_enforcement"]) * (q - adm)
            for i in d:
                mig[(i, j)] = (adm + leak[j]) * d[i] / tot
        for i in COUNTRIES:
            mig[(i, "W")] = self.in0 * w_share * D[i]["popr"] * math.exp(pull[(i, "W")])
        net = {j: _fs(mig[(i, j)] for i in NODES if i != j) - _fs(mig[(j, k)] for k in NODES if k != j) for j in COUNTRIES}

        # ---- per-country effects
        channels: dict[CountryId, dict[str, float]] = {}
        metrics: dict[CountryId, dict[str, float]] = {}
        sw = p["external.share_to_world"]
        rel_new: dict[str, float] = {}
        for c in COUNTRIES:
            d = D[c]
            pop_new = d["pop"] + net[c] / 12.0 / 1000.0
            net_rate = net[c] / d["pop"]
            net_share = net[c] / (d["pop"] * 1000.0)
            # immigrant stocks (shares of population, deviations from baseline)
            skill_mix = _mix(p, d["imm_skill_priority"])
            mv_rate = _alpha(p["external.tau_mature"])
            stock: dict[str, tuple[float, float]] = {}
            for gname in GROUPS:
                nn, mm = lat(f"imm.{c}.{gname}.n"), lat(f"imm.{c}.{gname}.m")
                move = nn * mv_rate
                nn = nn - move + net_share * (skill_mix[gname] if net_share >= 0 else self.mix0[gname]) / 12.0
                mm += move
                new[f"imm.{c}.{gname}.n"], new[f"imm.{c}.{gname}.m"] = nn, mm
                stock[gname] = (nn, mm)
            bf = self._benefit_factor(d["imm_benefit_access"])
            assim = p["external.assim_gain"]
            taxes = {"hi": p["external.tax_hi"], "mid": p["external.tax_mid"], "low": p["external.tax_low"]}
            bens = {"hi": p["external.ben_hi"], "mid": p["external.ben_mid"], "low": p["external.ben_low"]}
            rev_imm = 100.0 * _fs(stock[x][0] * taxes[x] + stock[x][1] * taxes[x] * (1.0 + assim) for x in GROUPS)
            sp_imm = 100.0 * _fs(
                (stock[x][0] * bf + stock[x][1]) * bens[x] + (stock[x][0] + stock[x][1]) * p["external.public_goods"] for x in GROUPS
            )
            sp_access = 100.0 * p["external.baseline_new_stock"] * _fs(self.mix0[x] * bens[x] for x in GROUPS) * (bf - 1.0)
            un_dev = lat(f"unauth.{c}") + ((leak[c] - self.leak0 * d["popr"]) / (d["pop"] * 1000.0) - lat(f"unauth.{c}") / p["external.tau_unauth"]) / 12.0
            new[f"unauth.{c}"] = un_dev
            path = d["imm_legal_status_path"] - lv0["imm_legal_status_path"]
            unauth = p["external.unauth_base"] + un_dev
            rev_path = 100.0 * unauth * path / 100.0 * p["external.legal_tax"]
            sp_path = 100.0 * unauth * path / 100.0 * p["external.legal_benefit"]
            enf = p["external.enforcement_cost"] * ((d["imm_border_enforcement"] / lv0["imm_border_enforcement"]) ** p["external.enforcement_cost_exp"] - 1.0)
            aid = d["fp_foreign_aid"] - lv0["fp_foreign_aid"]
            # trade
            tariff_rev = d["trade_tariff"] / 100.0 * im[c] - tau0 / 100.0 * self.m0f * 100.0
            lam, lam0 = policy_sh[c][c], self.s0[c][c]
            tfp_tgt = p["external.tfp_pass"] * (-100.0 / eps) * math.log(lam / lam0)
            tfp_tgt += p["external.tfp_competition"] * math.log((1.0 - lam) / (1.0 - lam0))
            tfp_tgt += p["external.tfp_innovation"] * 100.0 * _fs((stock["hi"][0], stock["hi"][1]))
            tfp = _adj(lat(f"tfp.{c}"), _soft(tfp_tgt, p["external.tfp_cap"]), p["external.tau_tfp"])
            new[f"tfp.{c}"] = tfp
            lvl_tgt = 100.0 * p["external.pass_tariff"] * p["external.cpi_import_weight"] * math.log((100.0 + d["trade_tariff"]) / (100.0 + tau0))
            lvl_tgt += p["external.world_price_pass"] * gpr
            lvl = _adj(lat(f"lvl.{c}"), lvl_tgt, p["external.tau_price_level"])
            new[f"lvl.{c}"] = lvl
            infl = 12.0 * (lvl - lat(f"lvl.{c}"))
            supply = 100.0 * _fs((*stock["low"], 0.25 * stock["mid"][0], 0.25 * stock["mid"][1])) / p["external.low_skill_lf_share"]
            w_imp = 100.0 * X[("W", c)] / yact[c] - 100.0 * self.m0f * sw
            lw = _adj(lat(f"lw.{c}"), -p["external.wage_supply_elasticity"] * supply - p["external.import_competition_wage"] * w_imp, p["external.tau_lowwage"])
            new[f"lw.{c}"] = lw
            nx = (exp_bn[c] - imp_bn[c]) / yact[c]
            e_nx = eps * 2.0 * self.m0f
            new[f"rer.{c}"] = _soft(_adj(rer[c], rer[c] + nx / e_nx, p["external.tau_rer"]), p["external.rer_cap"])
            ch = {
                "demand": p["external.mult_exports"] * (ex[c] - 100.0 * self.m0f) - p["external.mult_imports"] * (im[c] - 100.0 * self.m0f),
                "tfp": tfp, "inflation": infl, "ext_revenue": tariff_rev + rev_imm + rev_path,
                "ext_spending": aid + enf + sp_imm + sp_access + sp_path,
                "ext_labor_supply": p["external.lf_per_migrant"] * net_share * 100.0,
                "ext_low_skill_wage": lw, "ext_housing_demand": p["external.housing_per_pop"] * 100.0 * (pop_new / self.pop0 - 1.0),
            }
            channels[c] = {k: v for k, v in ch.items() if abs(v) > 1e-9}
            metrics[c] = {
                "exports_gdp": ex[c], "imports_gdp": im[c], "trade_balance": ex[c] - im[c],
                "net_migration_rate": net_rate, "population_millions": pop_new,
            }

        # ---- relations
        for a in NODES:
            for bn in NODES:
                if a >= bn:
                    continue
                tight = _fs(
                    (D[bn]["trade_tariff"] + ret.get((bn, a), 0.0) - tau0, D[a]["trade_tariff"] + ret.get((a, bn), 0.0) - tau0)
                )
                tgt = self.r0 - p["external.rel_tariff"] * tight / 100.0
                tgt += p["external.rel_engagement"] * ((D[a]["fp_engagement"] - lv0["fp_engagement"]) + (D[bn]["fp_engagement"] - lv0["fp_engagement"])) / 200.0
                share = {k: (p["external.aid_to_world"] if k == "W" else (1 - p["external.aid_to_world"]) / 2.0) for k in NODES}
                tgt += p["external.rel_aid"] * (
                    (D[a]["fp_foreign_aid"] - lv0["fp_foreign_aid"]) * share[bn] + (D[bn]["fp_foreign_aid"] - lv0["fp_foreign_aid"]) * share[a]
                )
                if "W" in (a, bn):
                    cn = bn if a == "W" else a
                    tgt -= p["external.conflict_relations"] * env["conflict"] * (1.0 + 0.5 * (D[cn]["fp_engagement"] - lv0["fp_engagement"]) / 100.0)
                key = pair_key(a, bn)
                rel_new[key] = min(max(_adj(state.relations.get(key, self.r0), tgt, p["external.tau_relations"]), -1.0), 1.0)
        for c in COUNTRIES:
            metrics[c]["foreign_relations"] = 100.0 * _fs(v for k, v in rel_new.items() if c in k.split("-")) / 3.0

        flows = [
            BilateralFlow(source=k, target=j, exports=X[(k, j)], migrants=mig[(k, j)])  # type: ignore[arg-type]
            for k in NODES for j in NODES if k != j
        ]
        out = ExternalState(month=month, world_demand_gap=gw, world_price_gap=gpr, relations=rel_new, flows=flows, latent=new)
        return out, channels, metrics
