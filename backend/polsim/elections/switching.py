"""Politicians changing party (connected mode only), checked each January with one rule for every party and country.

A member considers the party whose nearest faction and district support suit them best:
    gain = 2 * ln(district share of that party / district share of their own) - 1.2 * (extra ideological distance)
    P(switch this year) = min(0.30, 0.02 * exp(gain) * (1 + ambition))
Switching is rare while a district backs the member's party and becomes likelier as the district moves away. Presidents,
vice presidents, chamber leaders and committee chairs do not switch. Coefficients are modeling assumptions."""

import math

from ..contracts.common import CountryId
from ..contracts.interfaces import SimContext
from ..contracts.people import Politician
from ..population.parties import PARTIES, starting_mix
from .electorate import district_lean, weighted_lean
from .util import AXES, clip, faction_balance, party_factions

PARTY_NAME = {"R": "Republican Party", "D": "Democratic Party", "L": "Libertarian Party"}


def _distance(a: dict[str, float], b: dict[str, float]) -> float:
    return math.sqrt(sum((a.get(k, 0.0) - b.get(k, 0.0)) ** 2 for k in AXES))


def switch_probability(own_share: float, new_share: float, extra_distance: float, ambition: float) -> float:
    gain = 2.0 * math.log((new_share + 0.03) / (own_share + 0.03)) - 1.2 * extra_distance
    return min(0.30, 0.02 * math.exp(gain) * (1.0 + ambition))


async def run_year(ctx: SimContext, c: CountryId) -> None:
    cs = ctx.country(c)
    inst = cs.institutions
    fixed = set(inst.leadership.values()) | {m.chair_id for m in inst.committees.values() if m.chair_id}
    baseline = starting_mix(ctx.static, ctx.config, c)
    access = float(cs.levers.get("lib_voting_access", 50.0))  # type: ignore[arg-type]
    national = weighted_lean(ctx.frames.get(c), access, baseline)
    factions = {p: party_factions(ctx.static, p) for p in PARTIES}
    rng = ctx.rng(f"elections.switching.{c}")
    changed: dict[str, Politician] = {}
    for p in sorted((x for x in cs.politicians.values() if x.role in ("representative", "senator")), key=lambda x: x.id):
        u = float(rng.random())
        if p.id in fixed:
            continue
        lean = district_lean(p.district_profile, national, baseline)
        near = {k: min(factions[k], key=lambda f: (_distance(p.ideology_vector, f.ideology), f.id)) for k in PARTIES}
        dist = {k: _distance(p.ideology_vector, near[k].ideology) for k in PARTIES}
        options = {
            k: switch_probability(lean[p.party], lean[k], dist[k] - dist[p.party], p.ambition)
            for k in PARTIES if k != p.party
        }
        new = max(options, key=lambda k: (options[k], k))
        if u >= options[new]:
            continue
        old, f = p.party, near[new]
        p.party = new  # type: ignore[assignment]
        p.faction = f.id
        p.ideology_vector = {k: round(clip(0.65 * v + 0.35 * f.ideology.get(k, 0.0), -1.0, 1.0), 3) for k, v in p.ideology_vector.items()}
        changed[p.id] = p
        ctx.emit("headline", {
            "text": f"{p.name} leaves the {PARTY_NAME[old]} and joins the {PARTY_NAME[new]}", "kind": "party_switch", "ref_id": p.id,
        }, c)
    if changed:
        cs.factions_balance = faction_balance(cs)
        ctx.emit("politicians.updated", {"politicians": changed}, c)
        ctx.emit("institutions.updated", {"institutions": inst, "factions_balance": cs.factions_balance}, c)
