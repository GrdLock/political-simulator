"""Executive orders: at most `executive.max_orders_per_year` per sim-year, small moves on non-tax, non-appropriation
levers. Each order is a Law with source='executive_order' and the constitutional tag 'separation_of_powers'."""

from pydantic import BaseModel, Field

from ..common.rng import rng_for
from ..contracts.common import CountryId
from ..contracts.interfaces import SimContext
from ..contracts.legislation import ExecutiveOrder, Law, LeverChange
from ..legislature.agenda import condition_notes
from ..legislature.util import fmt_num, month_of_year, settled_levers, year_index
from . import prompts

MAX_MOVE_SHARE = 0.15
"""Largest move, as a share of the lever's range."""
BLOCKED_DOMAINS = frozenset({"taxes", "spending", "government_structure", "monetary"})
LAG_MONTHS = 1
PHASE_IN_YEARS = 0.5
TAG = "separation_of_powers"


class OrderChoice(BaseModel):
    option: int = Field(ge=1)
    title: str = Field(default="", max_length=140)
    text: str = Field(default="", max_length=400)


def eligible(ctx: SimContext, lever_id: str) -> bool:
    lv = ctx.static.levers[lever_id]
    return (
        lv.type == "continuous" and lv.domain not in BLOCKED_DOMAINS and not lever_id.startswith(("tax_", "spend_"))
        and "GDP" not in lv.unit and "$" not in lv.unit
    )


def order_months(ctx: SimContext, c: CountryId, year: int, cap: int) -> set[int]:
    rng = rng_for(ctx.world.seed, f"eo.months.{c}.{year}", 0)
    picks = rng.choice(11, size=min(cap, 11), replace=False)
    return {int(i) + 2 for i in picks}  # months 2-12 (a new president has settled in by February)


def candidates(ctx: SimContext, c: CountryId, vec: dict[str, float], year: int) -> list[LeverChange]:
    cs = ctx.country(c)
    settled = settled_levers(ctx, c)
    recent = {
        x.lever_id for law in cs.laws.values() if ctx.month - law.enacted_month < 12 for x in law.lever_changes
    }
    rng = rng_for(ctx.world.seed, f"eo.cands.{c}.{year}", 0)
    scored: list[tuple[float, LeverChange]] = []
    for lid in sorted(ctx.static.levers):
        if not eligible(ctx, lid) or lid in recent or lid not in settled:
            continue
        lv = ctx.static.levers[lid]
        assert lv.min is not None and lv.max is not None
        load = sum(vec.get(a, 0.0) * x for a, x in lv.ideology.items())
        if abs(load) < 0.05:
            continue
        cur = float(settled[lid])  # type: ignore[arg-type]
        step = (0.08 + 0.06 * float(rng.random())) * (lv.max - lv.min)
        new = round(min(lv.max, max(lv.min, cur + (step if load > 0 else -step))), 2)
        if abs(new - cur) < 1e-9:
            continue
        scored.append((abs(load) * (0.8 + 0.4 * float(rng.random())), LeverChange(
            lever_id=lid, from_value=cur, to_value=new, phase_in_years=PHASE_IN_YEARS)))
    scored.sort(key=lambda x: (-x[0], x[1].lever_id))
    return [ch for _, ch in scored[:6]]


def _describe(ctx: SimContext, ch: LeverChange) -> str:
    lv = ctx.static.levers[ch.lever_id]
    verb = "Raise" if float(ch.to_value) > float(ch.from_value) else "Lower"  # type: ignore[arg-type]
    unit = f" {lv.unit}" if lv.unit else ""
    return f"{verb} {lv.name} from {fmt_num(ch.from_value)} to {fmt_num(ch.to_value)}{unit}"


async def run_month(ctx: SimContext, c: CountryId) -> None:
    cs = ctx.country(c)
    pres = cs.politicians.get(cs.institutions.president_id or "")
    if pres is None:
        return
    cap = int(ctx.static.sim.get("executive", {}).get("max_orders_per_year", 1))
    year = year_index(ctx.month)
    issued = sum(1 for o in cs.executive_orders.values() if year_index(o.month) == year)
    if issued >= cap or month_of_year(ctx.month) not in order_months(ctx, c, year, cap):
        return
    options = candidates(ctx, c, pres.ideology_vector, year)
    if not options:
        return

    def fallback() -> OrderChoice:
        return OrderChoice(option=1, title=_describe(ctx, options[0])[:140], text=_describe(ctx, options[0]) + ".")

    def validate(out: OrderChoice) -> list[str]:
        return [] if 1 <= out.option <= len(options) else [f"option must be between 1 and {len(options)}"]

    out = await ctx.llm.complete(
        "president", country=c, month=ctx.month, system=prompts.ORDER_SYSTEM,
        prompt=prompts.order_prompt(ctx, pres, [_describe(ctx, o) for o in options], condition_notes(ctx, c)),
        schema=OrderChoice, fallback=fallback, validate=validate,
    )
    if validate(out):
        out = fallback()
    ch = options[out.option - 1]
    title = out.title.strip() or _describe(ctx, ch)
    text = out.text.strip() or _describe(ctx, ch) + "."
    law = Law(
        id=ctx.new_id(c, "law", cs.laws), country=c, bill_id=None, source="executive_order", title=title,
        summary=text, text=text, enacted_month=ctx.month, effective_month=ctx.month + LAG_MONTHS, lever_changes=[ch],
        constitutional_tags=[TAG],
    )
    order = ExecutiveOrder(
        id=ctx.new_id(c, "eo", cs.executive_orders), country=c, president_id=pres.id, title=title, text=text,
        month=ctx.month, law_id=law.id,
    )
    cs.laws[law.id] = law
    cs.executive_orders[order.id] = order
    ctx.emit("executive_order.issued", {"order": order, "law": law}, c)
    ctx.emit("law.updated", {"law": law, "change": "enacted"}, c)
    ctx.emit("headline", {"text": f"President issues executive order: {title}", "kind": "executive_order", "ref_id": order.id}, c)
