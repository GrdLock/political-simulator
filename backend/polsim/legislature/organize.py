"""Start-of-Congress organization: leadership by internal vote, committees and chairs."""

import math
import re

from ..common.rng import rng_for
from ..contracts.common import Chamber, CountryId, VoteChoice
from ..contracts.institutions import Committee
from ..contracts.interfaces import SimContext
from ..contracts.legislation import FactionTally, Vote
from ..contracts.people import Politician
from .util import COMMITTEE_NAMES, chamber_members, committee_id

ROLE_RE = re.compile(r"\s*\[Role: [^\]]*\]")
INTEREST_WORDS: dict[str, tuple[str, ...]] = {
    "ways_means": ("tax", "revenue", "business"), "appropriations": ("spending", "budget", "defense"),
    "health": ("health", "medic", "pharma"), "judiciary": ("law", "justice", "civil", "gun", "police"),
    "commerce_labor": ("labor", "union", "worker", "business", "trade"),
    "energy_environment": ("energy", "environment", "oil", "climate", "housing"),
    "education": ("education", "school", "teacher", "student"), "rules": ("government", "reform"),
}


def _seniority(p: Politician) -> float:
    return 1.0 + p.terms_served


def _dist(a: Politician, b: Politician) -> float:
    axes = set(a.ideology_vector) | set(b.ideology_vector)
    if not axes:
        return 0.0
    return math.sqrt(sum((a.ideology_vector.get(k, 0.0) - b.ideology_vector.get(k, 0.0)) ** 2 for k in axes) / len(axes))


def _internal_vote(
    ctx: SimContext, c: CountryId, chamber: Chamber, office: str, voters: list[Politician],
    candidates: list[Politician], stream: str,
) -> tuple[Politician, Vote]:
    """Each voter backs the candidate closest to them, with a bonus for own faction and for seniority."""
    cs = ctx.country(c)
    rng = rng_for(ctx.world.seed, f"organize.{stream}.{c}", ctx.month)
    counts: dict[str, int] = {p.id: 0 for p in candidates}
    choice_of: dict[str, str] = {}
    for v in voters:
        best, best_s = candidates[0], -1e9
        for cand in candidates:
            s = (
                1.2 * (cand.faction == v.faction) + 1.0 * (1 - _dist(v, cand)) + 0.25 * math.log(_seniority(cand))
                + float(rng.normal(0.0, 0.3))
            )
            if s > best_s:
                best, best_s = cand, s
        counts[best.id] += 1
        choice_of[v.id] = best.id
    winner_id = max(sorted(counts), key=lambda i: counts[i])
    winner = cs.politicians[winner_id]
    member_votes: dict[str, VoteChoice] = {v.id: ("yea" if choice_of[v.id] == winner_id else "nay") for v in voters}
    tallies: dict[str, FactionTally] = {}
    for v in voters:
        t = tallies.setdefault(v.faction, FactionTally(faction=v.faction))
        if member_votes[v.id] == "yea":
            t.yea += 1
        else:
            t.nay += 1
    yeas = sum(1 for x in member_votes.values() if x == "yea")
    vote = Vote(
        id=ctx.new_id(c, "vote", cs.votes), country=c, chamber=chamber, stage="leadership",
        subject=f"Election of {office}: {winner.name}", month=ctx.month, member_votes=member_votes,
        tally=sorted(tallies.values(), key=lambda t: t.faction), yeas=yeas, nays=len(voters) - yeas, threshold=0.0,
        result="passed",
    )
    cs.votes[vote.id] = vote
    ctx.emit("vote.held", {"vote": vote}, c)
    return winner, vote


def _candidates(ctx: SimContext, members: list[Politician], exclude: set[str], k: int = 5) -> list[Politician]:
    size: dict[str, int] = {}
    for m in members:
        size[m.faction] = size.get(m.faction, 0) + 1
    ranked = sorted(
        (m for m in members if m.id not in exclude),
        key=lambda m: (-(size[m.faction] / len(members)) * _seniority(m), m.id),
    )
    out: list[Politician] = []
    seen_f: dict[str, int] = {}
    for m in ranked:  # at most two candidates per faction keeps the field varied
        if seen_f.get(m.faction, 0) < 2:
            out.append(m)
            seen_f[m.faction] = seen_f.get(m.faction, 0) + 1
        if len(out) >= k:
            break
    return out or ranked[:1]


def _committee_size(n: int, chamber: Chamber) -> int:
    base = max(5, round(n / (7 if chamber == "house" else 3)))
    return base + (1 - base % 2)


def _set_role(p: Politician, role: str | None) -> None:
    bio = ROLE_RE.sub("", p.bio)
    p.bio = f"{bio} [Role: {role}]".strip() if role else bio.strip()


async def organize_congress(ctx: SimContext, c: CountryId) -> None:
    cs = ctx.country(c)
    inst = cs.institutions
    house, senate = chamber_members(cs, "house"), chamber_members(cs, "senate")
    if not house and not senate:
        return
    if inst.committees:
        inst.congress_number += 1
    roles: dict[str, str] = {}

    leadership: dict[str, str] = {}
    taken: set[str] = set()
    if house:
        speaker, _ = _internal_vote(ctx, c, "house", "Speaker of the House", house, _candidates(ctx, house, taken), "speaker")
        leadership["speaker"] = speaker.id
        taken.add(speaker.id)
        roles[speaker.id] = "Speaker of the House"
        leader, _ = _internal_vote(
            ctx, c, "house", "House Majority Leader", house, _candidates(ctx, house, taken), "house_leader"
        )
        leadership["house_majority_leader"] = leader.id
        roles[leader.id] = "House Majority Leader"
    if senate:
        sl, _ = _internal_vote(
            ctx, c, "senate", "Senate Majority Leader", senate, _candidates(ctx, senate, set()), "senate_leader"
        )
        leadership["senate_majority_leader"] = sl.id
        roles[sl.id] = "Senate Majority Leader"
    inst.leadership = leadership

    committees: dict[str, Committee] = {}
    for chamber, members in (("house", house), ("senate", senate)):
        if not members:
            continue
        idx = 0 if chamber == "house" else 1
        size = min(len(members), _committee_size(len(members), chamber))  # type: ignore[arg-type]
        for key in ctx.static.sim.get("legislature", {}).get("committees", list(COMMITTEE_NAMES)):
            rng = rng_for(ctx.world.seed, f"organize.members.{c}.{chamber}.{key}", ctx.month)
            words = INTEREST_WORDS.get(key, ())
            w = []
            for m in members:
                match = sum(1 for i in m.interests if any(x in i.lower() for x in words))
                w.append(1.0 + 1.5 * match + 0.2 * _seniority(m))
            probs = [x / sum(w) for x in w]
            picks = rng.choice(len(members), size=size, replace=False, p=probs)
            chosen = [members[int(i)] for i in picks]
            cands = _candidates(ctx, chosen, set(), k=min(4, len(chosen)))
            chair, _ = _internal_vote(ctx, c, chamber, f"{COMMITTEE_NAMES.get(key, (key, key))[idx]} Chair", chosen, cands, f"chair.{chamber}.{key}")  # type: ignore[arg-type]
            cid = committee_id(chamber, key)  # type: ignore[arg-type]
            committees[cid] = Committee(
                id=cid, name=COMMITTEE_NAMES.get(key, (key, key))[idx], chamber=chamber,  # type: ignore[arg-type]
                chair_id=chair.id, member_ids=sorted(m.id for m in chosen),
            )
            roles.setdefault(chair.id, f"Chair, {committees[cid].name} ({chamber})")
    inst.committees = committees

    changed: dict[str, Politician] = {}
    for p in cs.politicians.values():
        if p.role not in ("representative", "senator"):
            continue
        before = p.bio
        _set_role(p, roles.get(p.id))
        if p.bio != before:
            changed[p.id] = p
    ctx.emit("institutions.updated", {"institutions": inst, "factions_balance": cs.factions_balance}, c)
    leaders = {i: cs.politicians[i] for i in sorted(set(leadership.values()) | {x.chair_id for x in committees.values() if x.chair_id}) if i in cs.politicians}
    ctx.emit("politicians.updated", {"politicians": {**leaders, **changed}}, c)
