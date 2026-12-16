"""Scandal shocks. The shock schedule names a role slot; the same slot is hit in every country by the same amount."""

from ..common.rng import rng_for
from ..contracts.common import CountryId
from ..contracts.interfaces import SimContext
from ..contracts.people import Politician
from .util import clip

APPROVAL_DROP_PER_SEVERITY = 30.0
"""Approval points removed per unit of severity (modeling assumption)."""


def slot_holder(ctx: SimContext, c: CountryId, target_role: str, shock_id: str) -> Politician | None:
    """target_role is 'president', 'vice_president', 'cabinet', a leadership role, 'representative' or 'senator', optionally 'role:index'. Without an
    index a holder is drawn from a stream without the country id, so every country picks the same ordinal slot."""
    cs = ctx.country(c)
    role, _, idx = target_role.partition(":")
    if role in ("speaker", "house_majority_leader", "senate_majority_leader"):
        return cs.politicians.get(cs.institutions.leadership.get(role, ""))
    if role == "cabinet":  # no cabinet members are simulated; the President answers for them
        role = "president"
    if role == "president" and cs.institutions.president_id:
        return cs.politicians.get(cs.institutions.president_id)
    if role == "vice_president" and cs.institutions.vice_president_id:
        return cs.politicians.get(cs.institutions.vice_president_id)
    holders = sorted((p for p in cs.politicians.values() if p.role == role), key=lambda p: p.id)
    if not holders:
        return None
    if idx.isdigit():
        slot = int(idx)
    else:
        slot = int(rng_for(ctx.world.seed, f"scandal.slot.{shock_id}", 0).integers(0, 1_000_000))
    return holders[slot % len(holders)]


def apply_scandals(ctx: SimContext, c: CountryId) -> list[str]:
    """Lower the approval of the targeted official in the month a scandal starts. Returns the affected ids."""
    hit: dict[str, Politician] = {}
    for s in ctx.world.shock_schedule:
        if s.type != "scandal" or s.start_month != ctx.month or not s.target_role:
            continue
        p = slot_holder(ctx, c, s.target_role, s.id)
        if p is None:
            continue
        drop = round(APPROVAL_DROP_PER_SEVERITY * s.severity, 1)
        p.approval = round(clip(p.approval - drop, 0.0, 100.0), 1)
        hit[p.id] = p
        ctx.emit(
            "headline",
            {"text": f"Scandal involving {p.name} ({p.role.replace('_', ' ')}) lowers public approval", "kind": "scandal",
             "ref_id": p.id},
            c,
        )
    if hit:
        ctx.emit("politicians.updated", {"politicians": hit}, c)
    return sorted(hit)
