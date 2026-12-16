"""Ideology fit of lever changes and the deterministic pre-score used for votes."""

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..common.rng import rng_for
from ..contracts.common import CountryId
from ..contracts.interfaces import SimContext
from ..contracts.legislation import Bill, LeverChange
from ..contracts.people import Politician
from ..contracts.policy import PolicyCatalogEntry
from .util import chamber_members, numeric

if TYPE_CHECKING:
    from ..config import StaticData

FIT_SCALE = 8.0
"""A change worth 0.1 of an axis (e.g. a 10% of range move on a lever loading 1.0 on an axis the member holds at 1.0)
gives tanh(0.8) = 0.66."""


def change_loadings(change: LeverChange, static: "StaticData") -> dict[str, float]:
    """Axis movement caused by one lever change (normalised movement x lever loading; categoricals by value)."""
    lever = static.levers.get(change.lever_id)
    if lever is None:
        return {}
    if lever.type == "categorical":
        vi = lever.value_ideology or {}
        new = vi.get(str(change.to_value), {})
        old = vi.get(str(change.from_value), {})
        return {a: new.get(a, 0.0) - old.get(a, 0.0) for a in set(new) | set(old)}
    if lever.type == "boolean":
        if bool(change.to_value) == bool(change.from_value):
            return {}
        move = 1.0 if bool(change.to_value) else -1.0
    else:
        assert lever.min is not None and lever.max is not None
        a, b = numeric(change.from_value), numeric(change.to_value)
        span = lever.max - lever.min
        if a is None or b is None or span <= 0:
            return {}
        move = (b - a) / span
    return {axis: load * move for axis, load in lever.ideology.items()}


def ideology_fit(vector: dict[str, float], changes: list[LeverChange], static: "StaticData") -> float:
    """-1..1: how well a bundle of lever changes matches an ideology vector (+ = moves policy the way the holder wants)."""
    total = 0.0
    for ch in changes:
        for axis, load in change_loadings(ch, static).items():
            total += vector.get(axis, 0.0) * load
    return math.tanh(FIT_SCALE * total)


def _logit(p: float) -> float:
    p = min(0.97, max(0.03, p))
    return math.log(p / (1 - p))


def _sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z))


@dataclass
class BillFacts:
    """Everything about a bill the pre-score needs, computed once per vote."""

    bill: Bill
    changes: list[LeverChange]
    entries: list[PolicyCatalogEntry]
    deficit: float
    sponsor_faction: str | None
    static: "StaticData"
    country: CountryId
    seed: int
    month: int
    leader_stance: float = 0.0
    components: dict[str, dict[str, float]] = field(default_factory=dict)

    def faction_support(self, faction: str) -> float | None:
        vals = [e.faction_support[faction] for e in self.entries if faction in e.faction_support]
        return sum(vals) / len(vals) if vals else None

    def district_support(self, p: Politician) -> float | None:
        if not self.entries:
            return None
        lean = p.district_profile.lean
        tot = 0.0
        for e in self.entries:
            ps = e.party_support
            mean = (ps.R + ps.D + ps.L) / 3
            tot += (
                lean.get("R", 0.0) * ps.R + lean.get("D", 0.0) * ps.D + lean.get("L", 0.0) * ps.L
                + lean.get("I", 0.0) * mean
            )
        return tot / len(self.entries)


def gather_facts(ctx: SimContext, c: CountryId, bill: Bill) -> BillFacts:
    from .compiler import budget_hint, catalog_entries, expected_changes

    cs = ctx.country(c)
    changes = list(bill.compiled.lever_changes) if bill.compiled and bill.compiled.lever_changes else []
    if not changes:
        changes = expected_changes(ctx, c, bill) or []
    deficit = bill.compiled.budget_impact_estimate if bill.compiled else budget_hint(ctx, c, bill)
    sponsor = cs.politicians.get(bill.sponsor_id)
    return BillFacts(
        bill=bill, changes=changes, entries=catalog_entries(ctx, bill), deficit=deficit,
        sponsor_faction=sponsor.faction if sponsor else None, static=ctx.static, country=c, seed=ctx.world.seed,
        month=ctx.month,
    )


def member_logit(f: BillFacts, p: Politician, *, with_leader: bool = True) -> float:
    """Sum of the weighted evidence terms for one member. Catalog faction support dominates when present."""
    iv = p.ideology_vector
    fit = ideology_fit(iv, f.changes, f.static) if f.changes else 0.0
    fs = f.faction_support(p.faction)
    z = 0.0
    if fs is not None:
        z += 1.15 * _logit(fs)
    z += (0.8 if fs is not None else 2.0) * fit
    if with_leader:
        z += 0.9 * p.loyalty * f.leader_stance
    ds = f.district_support(p)
    if ds is not None:
        z += 1.2 * (ds - 0.5) * (1.3 - p.approval / 100.0)
    if f.sponsor_faction is not None:
        z += 0.5 if p.faction == f.sponsor_faction else 0.0
    z -= 1.6 * iv.get("austerity", 0.0) * math.tanh(f.deficit)
    if f.bill.is_budget:  # must-pass: the cost of a shutdown grows as the year-end deadline nears
        z += 0.7 + 0.35 * max(0, (f.month - 1) % 12 + 1 - int(f.static.sim.get("calendar", {}).get("budget_month", 9)))
    return z


def noise_for(f: BillFacts, p: Politician, label: str) -> float:
    rng = rng_for(f.seed, f"vote.noise.{f.country}.{f.bill.id}.{label}.{p.id}", 0)
    return float(rng.normal(0.0, 0.3))


def make_bill_prescore(
    ctx: SimContext, c: CountryId, bill: Bill, *, label: str = "floor", leader_id: str | None = None,
) -> Callable[[Politician], float]:
    """P(yea) for each member. `label` keeps noise independent between different votes on the same bill."""
    cs = ctx.country(c)
    f = gather_facts(ctx, c, bill)
    leader = cs.politicians.get(leader_id) if leader_id else None
    if leader is None:
        lid = cs.institutions.leadership.get("speaker")
        leader = cs.politicians.get(lid) if lid else None
    if leader is not None:
        f.leader_stance = math.tanh(member_logit(f, leader, with_leader=False) / 2.0)

    def prescore(p: Politician) -> float:
        return _sigmoid(member_logit(f, p) + noise_for(f, p, label))

    return prescore


def party_leader_for(ctx: SimContext, c: CountryId, chamber: str) -> str | None:
    lead = ctx.country(c).institutions.leadership
    return lead.get("speaker") if chamber == "house" else lead.get("senate_majority_leader")


def mean_support(ctx: SimContext, c: CountryId, bill: Bill, chamber: str = "house") -> float:
    """Average pre-score of a chamber, used for diagnostics."""
    ps = make_bill_prescore(ctx, c, bill)
    members = chamber_members(ctx.country(c), "house" if chamber == "house" else "senate")
    return sum(ps(m) for m in members) / max(1, len(members))
