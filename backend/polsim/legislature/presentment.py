"""Presentment: the President signs or vetoes."""

import math
from typing import Literal

from pydantic import BaseModel, Field

from ..common.rng import rng_for
from ..contracts.common import CountryId
from ..contracts.interfaces import SimContext
from ..contracts.legislation import Bill
from . import prompts
from .alignment import _logit, ideology_fit
from .compiler import catalog_entries


class PresidentDecision(BaseModel):
    decision: Literal["sign", "veto"]
    message: str = Field(default="", max_length=320)


def sign_probability(ctx: SimContext, c: CountryId, bill: Bill) -> float:
    pres = ctx.country(c).politicians.get(ctx.country(c).institutions.president_id or "")
    if pres is None:
        return 1.0
    changes = bill.compiled.lever_changes if bill.compiled else []
    fit = ideology_fit(pres.ideology_vector, changes, ctx.static) if changes else 0.0
    entries = catalog_entries(ctx, bill)
    vals = [e.faction_support[pres.faction] for e in entries if pres.faction in e.faction_support]
    z = 1.3 + 2.2 * fit
    if vals:
        z += _logit(sum(vals) / len(vals))
    impact = bill.compiled.budget_impact_estimate if bill.compiled else 0.0
    z -= 1.2 * pres.ideology_vector.get("austerity", 0.0) * math.tanh(impact)
    if bill.is_budget:
        z += 1.0
    return 1.0 / (1.0 + math.exp(-z))


async def decide(ctx: SimContext, c: CountryId, bill: Bill) -> PresidentDecision:
    cs = ctx.country(c)
    pres = cs.politicians.get(cs.institutions.president_id or "")
    if pres is None:
        return PresidentDecision(decision="sign", message="Signed.")
    p = sign_probability(ctx, c, bill)
    impact = bill.compiled.budget_impact_estimate if bill.compiled else 0.0

    def fallback() -> PresidentDecision:
        r = float(rng_for(ctx.world.seed, f"president.{c}.{bill.id}", ctx.month).random())
        if r < p:
            return PresidentDecision(decision="sign", message=f"I am signing {bill.title}; it fits my priorities.")
        return PresidentDecision(
            decision="veto",
            message=f"I am returning {bill.title} unsigned; its provisions and its {impact:+.2f}% of GDP effect on the deficit do not fit my priorities.",
        )

    def validate(out: PresidentDecision) -> list[str]:
        return [] if out.message.strip() else ["write a short message"]

    out = await ctx.llm.complete(
        "president", country=c, month=ctx.month, system=prompts.PRESIDENT_SYSTEM,
        prompt=prompts.president_prompt(ctx, pres, bill, bill.compiled.lever_changes if bill.compiled else [], impact, p),
        schema=PresidentDecision, fallback=fallback, validate=validate,
    )
    return out if out.message.strip() else fallback()
