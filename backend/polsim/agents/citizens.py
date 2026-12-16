"""Persona citizens: monthly discussion rounds and polls, memory, and ballots.

LLM output here only ever changes persona fields (posts, approval, stances, memory). It never writes to metrics.
Every call has a behavioural fallback (life events, conditions, party lean vs the governing party, law fit), so the
mock profile and failed calls still produce plausible, varied citizens. Selection of who talks or answers is country
free (same positions in every country); fallbacks key their noise on household id, not on the country.
"""

import asyncio
import math
from typing import Any, cast

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ..clock.activity import activity
from ..clock.calendar import month_of_year, sim_date
from ..common.rng import rng_for
from ..config import StaticData
from ..contracts.common import CountryId
from ..contracts.interfaces import SimContext
from ..contracts.legislation import Bill
from ..contracts.people import Citizen, CitizenPost, OpinionPoint, PollResult
from ..contracts.world import CountryState
from ..population.parties import governing_party
from . import prompts as P

RECORD_WEIGHT = 3.0
"""How much a citizen's approval of the government moves their vote for its party, next to 1.2 for their own party."""

MEMORY_ENTRIES = 4
MEMORY_MAX_CHARS = 900
"""About 225 tokens: inside the 300-token budget with room for the persona base line."""
OPINION_HISTORY_MAX = 40
STANCE_KEEP = 12


# ------------------------------------------------------------------ schemas
def _enum(values: list[str]) -> Any:
    return {"enum": values}


class ChatPost(BaseModel):
    id: str
    text: str = Field(min_length=8, max_length=400)
    sentiment: float = Field(ge=-1, le=1)
    topic: str = Field(json_schema_extra=_enum(P.issue_ids()))


class ChatterOut(BaseModel):
    posts: list[ChatPost]


class PollAnswer(BaseModel):
    id: str
    approval: int = Field(ge=0, le=100)
    issue: str = Field(json_schema_extra=_enum(P.issue_ids()))
    bill_1: int = Field(ge=-2, le=2)
    bill_2: int = Field(ge=-2, le=2)
    bill_3: int = Field(ge=-2, le=2)


class PollOut(BaseModel):
    answers: list[PollAnswer]


class Contest(BaseModel):
    """One ballot question. `candidates` maps a key (returned in the ballots) to a neutral description.
    `parties` (key -> R/D/L) and `ideology` (key -> axis vector) are optional and only sharpen the fallback."""

    model_config = ConfigDict(extra="forbid")
    id: str
    office: str
    candidates: dict[str, str]
    parties: dict[str, str] = Field(default_factory=dict)
    ideology: dict[str, dict[str, float]] = Field(default_factory=dict)


def _ballot_model(letters: list[str]) -> type[BaseModel]:
    class Row(BaseModel):
        id: str
        choice: str = Field(json_schema_extra=_enum(letters))

    class Ballots(BaseModel):
        votes: list[Row]

    return Ballots


# ------------------------------------------------------------------ behavioural model
_ISSUE_METRIC: dict[str, tuple[str, int, str, float]] = {
    # issue id: (metric, +1 if higher is better, 'pp' | 'rel', points of approval per unit change)
    "jobs_wages": ("unemployment", -1, "pp", 2.5),
    "cost_of_living": ("inflation", -1, "pp", 2.0),
    "health_care": ("coverage_rate", 1, "pp", 0.6),
    "housing": ("housing_cost_index", -1, "rel", 0.3),
    "crime_safety": ("violent_crime", -1, "rel", 0.25),
    "education": ("education_quality", 1, "rel", 0.5),
    "national_debt": ("debt_to_gdp", -1, "pp", 0.1),
    "environment": ("environmental_quality", 1, "rel", 0.4),
    "inequality": ("gini", -1, "rel", 0.4),
}


def _delta(static: StaticData, metrics: dict[str, float], key: str, mode: str) -> float | None:
    base = static.baseline_metrics.get(key)
    if base is None or key not in metrics:
        return None
    d = metrics[key] - base
    return d / abs(base) * 100.0 if mode == "rel" and base else d


def issue_concerns(static: StaticData, metrics: dict[str, float], c: Citizen) -> dict[str, float]:
    """Approval points each of the citizen's priority issues contributes (negative = conditions worse than at start)."""
    out: dict[str, float] = {}
    for label in c.issue_priorities:
        iid = P.issue_id_for_label(label)
        spec = _ISSUE_METRIC.get(iid or "")
        if not spec:
            continue
        d = _delta(static, metrics, spec[0], spec[2])
        if d is not None:
            out[iid or label] = float(np.clip(spec[1] * spec[3] * d, -6.0, 6.0))
    return out


def party_support(static: StaticData, bill: Bill, lean: str) -> float | None:
    """Sourced party support (0..1) for the catalog entries a bill is based on; None if it has none."""
    vals = []
    for ref in bill.catalog_refs:
        e = static.catalog.get(ref)
        if e is not None:
            s = e.party_support
            vals.append(s.model_dump()[lean] if lean in ("R", "D", "L") else (s.R + s.D + s.L) / 3)
    return float(np.mean(vals)) if vals else None


def law_fit(static: StaticData, cs: CountryState, c: Citizen, month: int) -> float:
    """-1..1: how well laws of the last 24 months match the citizen's party lean, from catalog party support."""
    fits = []
    for law in cs.laws.values():
        if law.status == "repealed" or law.enacted_month <= month - 24 or law.bill_id is None:
            continue
        b = cs.bills.get(law.bill_id)
        s = party_support(static, b, c.party_id) if b else None
        if s is not None:
            fits.append((s - 0.5) * 2.0)
    return float(np.mean(fits)) if fits else 0.0


def approval_target(static: StaticData, cs: CountryState, c: Citizen, month: int, governing: str) -> float:
    """Where a citizen's approval of the government settles, 5..95. Deterministic apart from small household noise."""
    mood = sum(e.impact * max(0.0, 1.0 - (month - e.month) / 12.0) for e in c.life_feed)
    t = 50.0 + 12.0 * float(np.clip(mood, -1.5, 1.5))
    m = cs.metrics
    econ = 0.0
    for key, gain in (("unemployment", -3.0), ("inflation_deviation", -2.0), ("gdp_growth", 1.5)):
        d = _delta(static, m, key, "pp")
        if d is not None:
            econ += gain * d
    t += float(np.clip(econ, -12.0, 12.0))
    t += sum(issue_concerns(static, m, c).values())
    if c.party_id in ("R", "D", "L"):
        t += 10.0 if c.party_id == governing else -10.0
    t += 6.0 * law_fit(static, cs, c, month)
    t += float(rng_for(c.household_id, "citizens.approval_noise", month).normal(0.0, 2.5))
    return float(np.clip(t, 5.0, 95.0))


def settle_approval(prev: float, target: float) -> float:
    return round(float(np.clip(0.5 * prev + 0.5 * target, 0.0, 100.0)), 1)


def fallback_stance(static: StaticData, bill: Bill, c: Citizen) -> int:
    s = party_support(static, bill, c.party_id)
    if s is None:
        return 0
    return int(np.clip(round((s - 0.5) * 4.0), -2, 2))


def fallback_issue(static: StaticData, cs: CountryState, c: Citizen) -> str:
    conc = issue_concerns(static, cs.metrics, c)
    if conc:
        worst = min(conc, key=lambda k: conc[k])
        if conc[worst] < 0:
            return worst
    return (P.issue_id_for_label(c.issue_priorities[0]) if c.issue_priorities else None) or P.issue_ids()[0]


_NEG = (
    "{event}Prices and paychecks aren't lining up for us, and I'd like to see more done about {topic}.",
    "{event}Honestly it feels like nobody in Washington is paying attention to {topic}.",
    "{event}I'm worried about where things are heading, mostly {topic}.",
    "{event}It's been a rough stretch. {topic_cap} is what keeps coming up at our kitchen table.",
)
_MID = (
    "{event}Not much has changed for us lately. Still watching what happens with {topic}.",
    "{event}Some things are better, some worse. {topic_cap} is what I care about most right now.",
    "{event}I'm waiting to see what Congress does about {topic} before I make up my mind.",
    "{event}Mixed feelings about the direction of the country. {topic_cap} matters most to us.",
)
_POS = (
    "{event}Things are going okay for us right now. I hope {topic} keeps moving the right way.",
    "{event}Feeling fairly good about how things are going, especially compared with a while ago.",
    "{event}We're doing alright. {topic_cap} is still on my mind, but I'm not complaining.",
    "{event}Decent month for us. Keeping an eye on {topic}.",
)


def fallback_post(static: StaticData, cs: CountryState, c: Citizen, month: int, approval: float) -> ChatPost:
    sentiment = float(np.clip((approval - 50.0) / 40.0, -1, 1))
    rng = rng_for(c.household_id, "citizens.post_template", month)
    topic = fallback_issue(static, cs, c)
    label = P.issue_label(topic)
    pool = _NEG if sentiment < -0.2 else _POS if sentiment > 0.2 else _MID
    event = ""
    want = [e for e in c.life_feed[-6:] if e.impact * (sentiment or 0.0) >= 0 and abs(e.impact) >= 0.3]
    if want:
        e = max(want, key=lambda x: abs(x.impact))
        event = e.text.rstrip(".")
        event = event[0].lower() + event[1:] if event else ""
        event = f"For us: {event}. "
    text = pool[int(rng.integers(len(pool)))].format(event=event, topic=label, topic_cap=label[0].upper() + label[1:])
    return ChatPost(id="", text=text, sentiment=round(sentiment, 2), topic=topic)


def update_memory(c: Citizen, month: int, entry: str) -> None:
    """Rolling deterministic summary: the persona's base line plus the last few dated entries, capped in size."""
    base, _, tail = c.memory_summary.partition(" Recent: ")
    entries = [x for x in tail.split(" | ") if x][-(MEMORY_ENTRIES - 1):]
    entries.append(f"m{month}: {entry}")
    text = f"{base} Recent: " + " | ".join(entries)
    while len(text) > MEMORY_MAX_CHARS and len(entries) > 1:
        entries.pop(0)
        text = f"{base} Recent: " + " | ".join(entries)
    c.memory_summary = text[:MEMORY_MAX_CHARS]


# ------------------------------------------------------------------ helpers
def _governing_name(ctx: SimContext, c: CountryId) -> str:
    return str(ctx.static.sim["countries"][governing_party(ctx.country(c))]["party_name"])


def _month_label(ctx: SimContext) -> str:
    d = sim_date(ctx.config.start_year, ctx.month)
    names = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
    return f"{names[int(d[5:7]) - 1]} {d[:4]}"


def _sorted_ids(cs: CountryState) -> list[str]:
    return sorted(cs.citizens)


def _chunks(items: list[Any], n: int) -> list[list[Any]]:
    return [items[i : i + n] for i in range(0, len(items), n)]


def _validate_ids(expected: list[str], got: list[str]) -> list[str]:
    errs = []
    missing = [x for x in expected if x not in got]
    extra = [x for x in got if x not in expected]
    dup = sorted({x for x in got if got.count(x) > 1})
    if missing:
        errs.append(f"missing ids: {', '.join(missing)}")
    if extra:
        errs.append(f"unknown ids: {', '.join(extra)}")
    if dup:
        errs.append(f"duplicate ids: {', '.join(dup)}")
    return errs


# ------------------------------------------------------------------ discussion
async def _chat_group(
    ctx: SimContext, c: CountryId, cs: CountryState, members: list[Citizen], governing: str, gi: int
) -> list[tuple[Citizen, ChatPost]]:
    tags = [f"P{i + 1}" for i in range(len(members))]
    brief = P.briefing(ctx.static, cs, _month_label(ctx))
    prompt = (
        f"{brief}\n\nPeople in this group:\n" + "\n".join(P.persona_line(m, t, governing=governing) for m, t in zip(members, tags, strict=True))
        + f"\n\nWrite one post per person. Use the ids {', '.join(tags)} exactly."
    )
    system = P.system_for(P.CHATTER_SYSTEM, _governing_name(ctx, c), issues=", ".join(P.issue_ids()))

    def fb() -> ChatterOut:
        posts = []
        for m, t in zip(members, tags, strict=True):
            ap = settle_approval(m.approval, approval_target(ctx.static, cs, m, ctx.month, governing))
            p = fallback_post(ctx.static, cs, m, ctx.month, ap)
            posts.append(p.model_copy(update={"id": t}))
        return ChatterOut(posts=posts)

    def validate(o: ChatterOut) -> list[str]:
        errs = _validate_ids(tags, [p.id for p in o.posts])
        texts = [p.text.strip().lower() for p in o.posts]
        if len(set(texts)) < len(texts):
            errs.append("two people wrote the same post; make each different")
        if any(len(p.text) > 300 for p in o.posts):
            errs.append("posts must be at most 40 words")
        bad = [p.topic for p in o.posts if p.topic not in P.issue_ids()]
        if bad:
            errs.append(f"topic must be one of the listed issue ids, got {bad[0]}")
        return errs

    out = await ctx.llm.complete(
        "citizen_chatter", country=c, month=ctx.month, system=system, prompt=prompt, schema=ChatterOut, fallback=fb,
        validate=validate,
    )
    by_tag = {p.id: p for p in out.posts}
    return [(m, by_tag[t]) for m, t in zip(members, tags, strict=True) if t in by_tag]


async def _discussion(ctx: SimContext, c: CountryId, cs: CountryState, governing: str) -> set[str]:
    pop = ctx.static.sim["population"]
    size, groups = int(pop["town_hall_size"]), int(pop["discussion_groups_per_round"])
    ids = _sorted_ids(cs)
    if not ids:
        return set()
    perm = rng_for(ctx.world.seed, "citizens.groups", ctx.month).permutation(len(ids))
    picked = [ids[int(i)] for i in perm[: size * groups]]
    batches = [b for b in _chunks(picked, size) if len(b) >= 2 or len(picked) == len(b)]
    async with activity(f"{cs.name}: citizen discussion"):
        results = await asyncio.gather(
            *(_chat_group(ctx, c, cs, [cs.citizens[i] for i in b], governing, gi) for gi, b in enumerate(batches))
        )
    touched: set[str] = set()
    n = 0
    for gi, rows in enumerate(results):
        channel = "town_hall" if gi % 2 == 0 else "social_feed"
        for cit, p in rows:
            n += 1
            post = CitizenPost(
                id=f"{c}-post-{ctx.month:03d}-{n:03d}", country=c, citizen_id=cit.id, citizen_name=cit.name, month=ctx.month,
                channel=channel, group_id=f"{c}-grp-{ctx.month:03d}-{gi + 1}", text=p.text.strip(), sentiment=float(p.sentiment),
                topic=P.issue_label(p.topic) if p.topic in P.issue_ids() else p.topic,
            )
            cs.posts.append(post)
            ctx.emit("citizen.post", {"post": post}, c)
            snippet = post.text if len(post.text) <= 70 else post.text[:67].rstrip() + "..."
            update_memory(cit, ctx.month, f"said '{snippet}'")
            touched.add(cit.id)
    return touched


# ------------------------------------------------------------------ polls
async def _poll_batch(
    ctx: SimContext, c: CountryId, cs: CountryState, members: list[Citizen], bills: list[Bill], governing: str
) -> list[tuple[Citizen, PollAnswer]]:
    tags = [f"P{i + 1}" for i in range(len(members))]
    brief = P.briefing(ctx.static, cs, _month_label(ctx), bills)
    prompt = (
        f"{brief}\n\nPeople polled:\n" + "\n".join(
            P.persona_line(m, t, governing=governing, anchor=approval_target(ctx.static, cs, m, ctx.month, governing))
            for m, t in zip(members, tags, strict=True)
        )
        + f"\n\nAnswer for each person. Use the ids {', '.join(tags)} exactly."
    )
    system = P.system_for(P.POLL_SYSTEM, _governing_name(ctx, c), issues=", ".join(P.issue_ids()), scale=P.SCALE_NOTE)

    def fb() -> PollOut:
        rows = []
        for m, t in zip(members, tags, strict=True):
            ap = settle_approval(m.approval, approval_target(ctx.static, cs, m, ctx.month, governing))
            st = [fallback_stance(ctx.static, b, m) for b in bills] + [0, 0, 0]
            rows.append(PollAnswer(
                id=t, approval=int(round(ap)), issue=fallback_issue(ctx.static, cs, m), bill_1=st[0], bill_2=st[1], bill_3=st[2],
            ))
        return PollOut(answers=rows)

    def validate(o: PollOut) -> list[str]:
        errs = _validate_ids(tags, [a.id for a in o.answers])
        if any(a.issue not in P.issue_ids() for a in o.answers):
            errs.append("issue must be one of the listed issue ids")
        if len(o.answers) > 3 and len({a.approval for a in o.answers}) == 1:
            errs.append("every person gave the same approval; answer each person individually")
        return errs

    out = await ctx.llm.complete(
        "poll_response", country=c, month=ctx.month, system=system, prompt=prompt, schema=PollOut, fallback=fb,
        validate=validate,
    )
    by_tag = {a.id: a for a in out.answers}
    return [(m, by_tag[t]) for m, t in zip(members, tags, strict=True) if t in by_tag]


async def _poll(ctx: SimContext, c: CountryId, cs: CountryState, governing: str) -> set[str]:
    batch_size = int(ctx.static.sim["population"]["poll_batch_size"])
    ids = _sorted_ids(cs)
    third = (ctx.month // 3) % 3
    sample = [cid for i, cid in enumerate(ids) if i % 3 == third] or ids
    bills = P.pending_bills(cs)
    async with activity(f"{cs.name}: opinion poll"):
        results = await asyncio.gather(
            *(_poll_batch(ctx, c, cs, [cs.citizens[i] for i in b], bills, governing) for b in _chunks(sample, batch_size))
        )
    rows = [r for batch in results for r in batch]
    if not rows:
        return set()
    changed: dict[str, Citizen] = {}
    w_total = sum(cit.weight for cit, _ in rows) or 1.0
    approval = 0.0
    issues: dict[str, float] = {}
    support = {b.id: 0.0 for b in bills}
    for cit, a in rows:
        wt = cit.weight / w_total
        approval += wt * a.approval
        issues[a.issue] = issues.get(a.issue, 0.0) + wt
        stances = [a.bill_1, a.bill_2, a.bill_3]
        for b, s in zip(bills, stances, strict=False):
            cit.stance_on_bills[b.id] = float(s)
            if s > 0:
                support[b.id] += wt
        keep = {k: v for k, v in cit.stance_on_bills.items() if k in cs.bills}
        cit.stance_on_bills = dict(list(keep.items())[-STANCE_KEEP:])
        cit.approval = float(a.approval)
        top = [P.issue_label(a.issue)] + [x for x in cit.issue_priorities if x != P.issue_label(a.issue)]
        cit.opinion_history = [*cit.opinion_history, OpinionPoint(month=ctx.month, approval=float(a.approval), top_issues=top[:3])][-OPINION_HISTORY_MAX:]
        update_memory(cit, ctx.month, f"rated the government {a.approval}, most wants action on {P.issue_label(a.issue)}")
        changed[cit.id] = cit
    top_issues = sorted(issues.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    poll = PollResult(
        country=c, month=ctx.month, approval=round(approval, 1), top_issues=[(P.issue_label(k), round(v, 3)) for k, v in top_issues],
        bill_support={k: round(v, 3) for k, v in support.items()}, sample_size=len(rows),
    )
    cs.polls.append(poll)
    ctx.emit("poll.result", {"poll": poll}, c)
    return set(changed)


async def run_month(ctx: SimContext, c: CountryId) -> None:
    """Discussion rounds and polls for one country, per config/sim.yaml `calendar`. Persona fields only."""
    cs = ctx.country(c)
    if not cs.citizens:
        return
    cal = ctx.static.sim["calendar"]
    moy = month_of_year(ctx.month)
    governing = governing_party(cs)
    touched: set[str] = set()
    if moy in cal["discussion_months"]:
        touched |= await _discussion(ctx, c, cs, governing)
    if moy in cal["poll_months"]:
        touched |= await _poll(ctx, c, cs, governing)
    if touched:
        ctx.emit("citizens.updated", {"citizens": {i: cs.citizens[i] for i in sorted(touched)}}, c)


# ------------------------------------------------------------------ ballots
def _fallback_choice(
    contest: Contest, keys: list[str], cit: Citizen, cs: CountryState, ctx: SimContext, governing: str
) -> str:
    scores = []
    ap = approval_target(ctx.static, cs, cit, ctx.month, governing)
    for k in keys:
        s = 0.0
        iv = contest.ideology.get(k)
        if iv and cit.ideology_vector:
            dist = math.sqrt(sum((cit.ideology_vector.get(a, 0.0) - iv.get(a, 0.0)) ** 2 for a in set(iv) | set(cit.ideology_vector)))
            s -= 1.5 * dist
        party = contest.parties.get(k)
        if party:
            if party == cit.party_id:
                s += 1.2
            if party == governing:
                s += (ap - 50.0) / 50.0 * RECORD_WEIGHT  # a happy citizen rewards the governing side, an unhappy one punishes it
        scores.append(s)
    rng = rng_for(cit.household_id, f"citizens.ballot.{len(keys)}", ctx.month)
    p = np.exp(np.array(scores) / 0.5)
    p = p / p.sum()
    return keys[int(rng.choice(len(keys), p=p))]


async def _ballot_batch(
    ctx: SimContext, c: CountryId, cs: CountryState, contest: Contest, order: list[str], members: list[Citizen], governing: str
) -> dict[str, str]:
    letters = [chr(ord("A") + i) for i in range(len(order))]
    tags = [f"P{i + 1}" for i in range(len(members))]
    brief = P.briefing(ctx.static, cs, _month_label(ctx))
    opts = "\n".join(f"{ltr}: {contest.candidates[k]}" for ltr, k in zip(letters, order, strict=True))
    prompt = (
        f"{brief}\n\nContest: {contest.office}\nOptions:\n{opts}\n\nVoters:\n"
        + "\n".join(P.persona_line(m, t, governing=governing) for m, t in zip(members, tags, strict=True))
        + f"\n\nGive each voter's choice. Use the ids {', '.join(tags)} exactly."
    )
    model = _ballot_model(letters)

    def fb() -> BaseModel:
        rows = []
        for m, t in zip(members, tags, strict=True):
            k = _fallback_choice(contest, order, m, cs, ctx, governing)
            rows.append({"id": t, "choice": letters[order.index(k)]})
        return model.model_validate({"votes": rows})

    def validate(o: BaseModel) -> list[str]:
        votes = cast(Any, o).votes
        errs = _validate_ids(tags, [v.id for v in votes])
        if any(v.choice not in letters for v in votes):
            errs.append(f"choice must be one of {', '.join(letters)}")
        return errs

    system = P.system_for(P.VOTE_SYSTEM, _governing_name(ctx, c))
    out = await ctx.llm.complete(
        "citizen_vote", country=c, month=ctx.month, system=system, prompt=prompt, schema=model, fallback=fb,
        validate=validate,
    )
    by_tag = {v.id: v.choice for v in cast(Any, out).votes}
    return {m.id: order[letters.index(by_tag[t])] for m, t in zip(members, tags, strict=True) if t in by_tag}


async def cast_ballots(ctx: SimContext, c: CountryId, contests: list[Contest]) -> dict[str, dict[str, str]]:
    """contest id -> citizen id -> candidate key. Every persona votes in every contest (turnout is the caller's job)."""
    cs = ctx.country(c)
    batch_size = int(ctx.static.sim["population"]["poll_batch_size"])
    ids = _sorted_ids(cs)
    governing = governing_party(cs)
    result: dict[str, dict[str, str]] = {}
    for contest in contests:
        keys = list(contest.candidates)
        if not keys or not ids:
            result[contest.id] = {}
            continue
        if len(keys) == 1:
            result[contest.id] = dict.fromkeys(ids, keys[0])
            continue
        tasks = []
        for bi, b in enumerate(_chunks(ids, batch_size)):
            perm = rng_for(ctx.world.seed, f"citizens.ballot_order.{bi}", ctx.month).permutation(len(keys))
            order = [keys[int(i)] for i in perm]
            tasks.append(_ballot_batch(ctx, c, cs, contest, order, [cs.citizens[i] for i in b], governing))
        async with activity(f"{cs.name}: citizens voting for {contest.office}"):
            parts = await asyncio.gather(*tasks)
        merged: dict[str, str] = {}
        for p in parts:
            merged.update(p)
        for i in ids:  # a batch that came back short is completed by the behavioural model
            if i not in merged:
                merged[i] = _fallback_choice(contest, keys, cs.citizens[i], cs, ctx, governing)
        result[contest.id] = merged
    return result
