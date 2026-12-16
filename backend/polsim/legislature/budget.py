"""Annual budget bill and the shutdown / continuing-resolution cycle.

The budget is an ordinary `is_budget` bill that moves a few spending and tax levers modestly. It is introduced in
`budget_month`. If no budget is enacted for the sim-year by December, a shutdown starts and lasts until a continuing
resolution passes (1-3 months, seeded)."""

import math
import re

from ..common.rng import rng_for
from ..contracts.common import CountryId
from ..contracts.interfaces import SimContext
from ..contracts.legislation import Bill, LeverChange, StageEvent
from ..contracts.people import Politician
from .alignment import ideology_fit
from .compiler import PLAN_PREFIX
from .util import TERMINAL, fmt_num, month_of_year, settled_levers, year_index
from .votes import hold_vote

SPEND_LEVERS = ("spend_defense", "spend_infrastructure", "spend_rnd", "spend_admin", "spend_business_subsidies")
TAX_LEVERS = ("tax_income_mid", "tax_sales", "tax_corporate", "tax_payroll", "tax_capital_gains")
MAX_BUDGET_BILLS_PER_YEAR = 3
FY_RE = re.compile(r"fy (\d+)")


def budget_year(bill: Bill) -> int | None:
    for h in bill.history[:1]:
        m = FY_RE.search(h.note)
        if m:
            return int(m.group(1))
    return None


def plan_budget(ctx: SimContext, c: CountryId, salt: int) -> list[tuple[str, float]]:
    """(lever, new value) pairs: modest moves, sized by deficit/debt stress and aimed by the leadership's ideology."""
    cs = ctx.country(c)
    static = ctx.static
    m = cs.metrics
    stress = 0.5 * math.tanh((m.get("deficit", 0.0) - 2.0) / 2.0) + 0.5 * math.tanh((m.get("debt_to_gdp", 40.0) - 60.0) / 40.0)
    members = [p for p in cs.politicians.values() if p.role in ("representative", "senator")]
    vec: dict[str, float] = {}  # the budget is written to carry the chamber: average member ideology
    for p in members:
        for a, v in p.ideology_vector.items():
            vec[a] = vec.get(a, 0.0) + v / len(members)
    settled = settled_levers(ctx, c)
    rng = rng_for(ctx.world.seed, f"budget.plan.{c}.{salt}", ctx.month)
    out: list[tuple[str, float]] = []

    def moved(lever_id: str, sign: float, frac: float) -> LeverChange | None:
        lv = static.levers.get(lever_id)
        if lv is None or lv.min is None or lv.max is None or lever_id not in settled:
            return None
        cur = float(settled[lever_id])  # type: ignore[arg-type]
        new = round(min(lv.max, max(lv.min, cur + sign * frac * (lv.max - lv.min))), 2)
        if abs(new - cur) < 1e-9:
            return None
        return LeverChange(lever_id=lever_id, from_value=cur, to_value=new)

    frac = 0.03 + 0.05 * min(1.0, abs(stress))
    cands: list[tuple[float, LeverChange]] = []
    for lid2 in SPEND_LEVERS:
        # each lever moves the way the governing coalition prefers; fiscal stress tilts the choice toward restraint
        options = [(sg, moved(lid2, sg, frac)) for sg in (1.0, -1.0)]
        scored = [
            (ideology_fit(vec, [ch], static) - 0.25 * stress * sg + float(rng.normal(0, 0.1)), ch)
            for sg, ch in options if ch is not None
        ]
        if scored:
            cands.append(max(scored, key=lambda x: x[0]))
    cands.sort(key=lambda x: (-x[0], x[1].lever_id))
    out += [(ch.lever_id, float(ch.to_value)) for sc, ch in cands[:3] if sc > 0]  # type: ignore[arg-type]
    if not out and cands:
        out.append((cands[0][1].lever_id, float(cands[0][1].to_value)))  # type: ignore[arg-type]

    tax_opts: list[tuple[float, LeverChange]] = []
    for lid2 in TAX_LEVERS:
        for sign in (1.0, -1.0):
            ch = moved(lid2, sign, 0.02 + 0.02 * float(rng.random()))
            if ch is not None:
                tax_opts.append((ideology_fit(vec, [ch], static) + float(rng.normal(0, 0.25)), ch))
    if tax_opts and float(rng.random()) < 0.7:
        best = max(tax_opts, key=lambda x: (x[0], x[1].lever_id))[1]
        out.append((best.lever_id, float(best.to_value)))  # type: ignore[arg-type]
    seen: dict[str, float] = {}
    for k, v in out:
        seen.setdefault(k, v)
    return list(seen.items())


def maybe_start_budget(ctx: SimContext, c: CountryId) -> Bill | None:
    cs = ctx.country(c)
    inst = cs.institutions
    year = year_index(ctx.month)
    cfg = ctx.static.sim.get("calendar", {})
    if month_of_year(ctx.month) < int(cfg.get("budget_month", 9)) or inst.budget_year_passed >= year:
        return None
    mine = [b for b in cs.bills.values() if b.is_budget and budget_year(b) == year]
    if any(b.stage not in TERMINAL for b in mine) or len(mine) >= MAX_BUDGET_BILLS_PER_YEAR:
        return None
    plan = plan_budget(ctx, c, len(mine))
    if not plan:
        return None
    lead = inst.leadership
    chair = inst.committees.get("house_appropriations")
    sponsor_id = (chair.chair_id if chair else None) or lead.get("speaker")
    if sponsor_id is None or sponsor_id not in cs.politicians:
        sponsor_id = sorted(cs.politicians)[0]
    n = len(mine) + 1
    title = f"Annual Budget Act, Year {year + 1}" + (f" (revision {n})" if n > 1 else "")
    bill = Bill(
        id=ctx.new_id(c, "bill", cs.bills), country=c, title=title, sponsor_id=sponsor_id, origin_chamber="house",
        text="", summary="Sets spending and tax levels for the coming year.",
        catalog_refs=[f"{PLAN_PREFIX}{k}={fmt_num(v)}" for k, v in plan], is_budget=True, stage="drafted",
        history=[StageEvent(
            stage="drafted", month=ctx.month, chamber="house", note=f"budget fy {year} levers={','.join(k for k, _ in plan)}",
        )],
        introduced_month=ctx.month,
    )
    cs.bills[bill.id] = bill
    ctx.emit("bill.updated", {"bill": bill}, c)
    return bill


def shutdown_start(month: int) -> int:
    """Month a shutdown that is active in `month` began: the December before (or this month if it is December)."""
    return month if month_of_year(month) == 12 else 12 * (year_index(month))


def _end_shutdown(ctx: SimContext, c: CountryId) -> None:
    cs = ctx.country(c)
    cs.institutions.shutdown_active = False
    ctx.emit("shutdown.ended", {}, c)
    ctx.emit("institutions.updated", {"institutions": cs.institutions, "factions_balance": cs.factions_balance}, c)
    ctx.emit("headline", {"text": "Government shutdown ends", "kind": "shutdown"}, c)


def budget_enacted(ctx: SimContext, c: CountryId, bill: Bill) -> None:
    cs = ctx.country(c)
    fy = budget_year(bill)
    fy = year_index(ctx.month) if fy is None else fy
    cs.institutions.budget_year_passed = max(cs.institutions.budget_year_passed, fy)
    ctx.emit("budget.passed", {"bill_id": bill.id, "sim_year": fy}, c)
    if cs.institutions.shutdown_active:
        _end_shutdown(ctx, c)
    else:
        ctx.emit("institutions.updated", {"institutions": cs.institutions, "factions_balance": cs.factions_balance}, c)


async def check_shutdown(ctx: SimContext, c: CountryId, dirty: set[str]) -> None:
    cs = ctx.country(c)
    inst = cs.institutions
    year = year_index(ctx.month)
    if not inst.shutdown_active:
        if month_of_year(ctx.month) == 12 and inst.budget_year_passed < year:
            inst.shutdown_active = True
            ctx.emit("shutdown.started", {"reason": f"No budget was enacted for year {year + 1}."}, c)
            ctx.emit("institutions.updated", {"institutions": inst, "factions_balance": cs.factions_balance}, c)
            ctx.emit("headline", {"text": "Government shutdown begins: no budget enacted", "kind": "shutdown"}, c)
        return
    start = shutdown_start(ctx.month)
    length = 1 + int(rng_for(ctx.world.seed, f"shutdown.len.{c}.{start}", 0).integers(0, 3))
    if ctx.month < start + length:
        return
    elapsed = ctx.month - start
    results = []
    seed = ctx.world.seed
    for chamber in ("house", "senate"):
        base = min(0.95, 0.6 + 0.1 * (elapsed - length))
        def prescore(p: Politician, base: float = base, chamber: str = chamber) -> float:
            n = float(rng_for(seed, f"cr.{c}.{chamber}.{p.id}", ctx.month).normal(0.0, 0.12))
            return min(1.0, max(0.0, base + n))

        vote = await hold_vote(
            ctx, c, chamber=chamber, stage="budget", subject="Continuing resolution to reopen government",  # type: ignore[arg-type]
            prescore=prescore, threshold=0.5,
            context="A continuing resolution funds government at current levels until a budget is enacted.",
            emit_politicians=False,
        )
        dirty.update(vote.member_votes)
        results.append(vote.result == "passed")
    if all(results):
        _end_shutdown(ctx, c)
