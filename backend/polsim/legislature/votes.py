"""Floor and committee votes: deterministic pre-score for clear cases, one batched LLM call for contested members."""

from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, Field

from ..common.rng import rng_for
from ..contracts.common import Chamber, CountryId, VoteChoice
from ..contracts.interfaces import SimContext
from ..contracts.legislation import Bill, FactionTally, Vote
from ..contracts.people import Politician
from . import prompts
from .util import chamber_members


class LegVote(BaseModel):
    id: str
    vote: Literal["yea", "nay", "abstain"]
    reason: str = Field(default="", max_length=240)


class LegVoteBatch(BaseModel):
    votes: list[LegVote]


def _leader_id(ctx: SimContext, c: CountryId, chamber: Chamber) -> str | None:
    lead = ctx.country(c).institutions.leadership
    return lead.get("speaker") if chamber == "house" else lead.get("senate_majority_leader")


def passes(yeas: int, nays: int, threshold: float) -> bool:
    cast = yeas + nays
    if cast == 0:
        return False
    share = yeas / cast
    return share > 0.5 if threshold <= 0.5 else share >= threshold - 1e-9


def template_rationale(ctx: SimContext, p: Politician, choice: VoteChoice, subject: str) -> str:
    f = ctx.static.factions.get(p.faction)
    short = f.short if f else "Member"
    topic = f.priorities[sum(map(ord, p.id)) % len(f.priorities)] if f and f.priorities else "district concerns"
    verb = {"yea": "supports", "nay": "opposes", "abstain": "abstains on"}[choice]
    return f"{short} member ({p.party}) {verb} {subject}, weighing {topic}."


async def hold_vote(
    ctx: SimContext, c: CountryId, *, chamber: Chamber,
    stage: Literal["committee", "cloture", "floor", "override", "confirmation", "leadership", "budget"],
    subject: str, prescore: Callable[[Politician], float], threshold: float, context: str,
    bill: Bill | None = None, members: list[str] | None = None, emit_politicians: bool = True,
) -> Vote:
    cs = ctx.country(c)
    cfg = ctx.static.sim.get("legislature", {})
    margin = float(cfg.get("contested_margin", 0.12))
    cap = int(cfg.get("max_llm_votes_per_floor_vote", 8))
    n_sample = int(cfg.get("rationale_sample", 4))

    if members is None:
        pool = chamber_members(cs, chamber)
    else:
        pool = sorted((cs.politicians[m] for m in members if m in cs.politicians), key=lambda p: p.id)
    vote_id = ctx.new_id(c, "vote", cs.votes)
    probs = {p.id: min(1.0, max(0.0, float(prescore(p)))) for p in pool}
    choices: dict[str, VoteChoice] = {p.id: ("yea" if probs[p.id] >= 0.5 else "nay") for p in pool}
    contested = sorted((p for p in pool if abs(probs[p.id] - 0.5) < margin), key=lambda p: (abs(probs[p.id] - 0.5), p.id))
    rng = rng_for(ctx.world.seed, f"vote.draw.{c}.{vote_id}", ctx.month)
    # Contested members the LLM does not see still get a seeded draw around their pre-score.
    for p in contested[cap:]:
        choices[p.id] = "yea" if float(rng.random()) < probs[p.id] else "nay"
    llm_members = contested[:cap]
    reasons: dict[str, str] = {}
    if llm_members:
        ids = [p.id for p in llm_members]

        def fallback() -> LegVoteBatch:
            r = rng_for(ctx.world.seed, f"vote.fallback.{c}.{vote_id}", ctx.month)
            return LegVoteBatch(votes=[
                LegVote(id=i, vote="yea" if float(r.random()) < probs[i] else "nay") for i in ids
            ])

        def validate(out: LegVoteBatch) -> list[str]:
            errs = [f"unknown member id {v.id}" for v in out.votes if v.id not in ids]
            errs += [f"missing vote for {i}" for i in ids if i not in {v.id for v in out.votes}]
            return errs

        out = await ctx.llm.complete(
            "legislator_vote", country=c, month=ctx.month, system=prompts.VOTE_SYSTEM,
            prompt=prompts.vote_prompt(ctx, subject, context, llm_members, probs), schema=LegVoteBatch,
            fallback=fallback, validate=validate,
        )
        by_id = {v.id: v for v in out.votes if v.id in ids}
        fb = {v.id: v for v in fallback().votes}
        for i in ids:
            v = by_id.get(i) or fb[i]
            choices[i] = v.vote
            if v.reason:
                reasons[i] = v.reason

    yeas = sum(1 for v in choices.values() if v == "yea")
    nays = sum(1 for v in choices.values() if v == "nay")
    tallies: dict[str, FactionTally] = {}
    for p in pool:
        t = tallies.setdefault(p.faction, FactionTally(faction=p.faction))
        ch = choices[p.id]
        if ch == "yea":
            t.yea += 1
        elif ch == "nay":
            t.nay += 1
        else:
            t.abstain += 1

    sampled: list[str] = [p.id for p in llm_members if p.id in reasons][:n_sample]
    rest = [p.id for p in pool if p.id not in sampled]
    if rest and len(sampled) < n_sample:
        picks = rng_for(ctx.world.seed, f"vote.sample.{c}.{vote_id}", ctx.month).permutation(len(rest))
        sampled += [rest[int(i)] for i in picks[: n_sample - len(sampled)]]
    rationales = {
        i: reasons.get(i) or template_rationale(ctx, cs.politicians[i], choices[i], subject) for i in sampled
    }

    vote = Vote(
        id=vote_id, country=c, chamber=chamber, stage=stage, bill_id=bill.id if bill else None, subject=subject,
        month=ctx.month, member_votes=choices, rationales=rationales, contested_member_ids=[p.id for p in llm_members],
        tally=sorted(tallies.values(), key=lambda t: t.faction), yeas=yeas, nays=nays, threshold=threshold,
        result="passed" if passes(yeas, nays, threshold) else "failed",
    )
    cs.votes[vote_id] = vote
    if bill is not None:
        bill.vote_ids.append(vote_id)

    leader = _leader_id(ctx, c, chamber)
    ref: VoteChoice | None = choices.get(leader) if leader else None
    if ref is None:
        ref = "yea" if yeas >= nays else "nay"
    for p in pool:
        p.votes_cast += 1
        if choices[p.id] != "abstain":
            p.loyalty = round(0.97 * p.loyalty + 0.03 * (1.0 if choices[p.id] == ref else 0.0), 4)
    ctx.emit("vote.held", {"vote": vote}, c)
    if emit_politicians:
        flush_politicians(ctx, c, [p.id for p in pool])
    return vote


def flush_politicians(ctx: SimContext, c: CountryId, ids: list[str] | set[str]) -> None:
    cs = ctx.country(c)
    changed = {i: cs.politicians[i] for i in sorted(set(ids)) if i in cs.politicians}
    if changed:
        ctx.emit("politicians.updated", {"politicians": changed}, c)
