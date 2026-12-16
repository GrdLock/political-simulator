"""Bill drafting, committee markup (amendments) and floor debate excerpts."""

import re
from typing import Literal

from pydantic import BaseModel, Field

from ..common.rng import rng_for
from ..contracts.common import Chamber, CountryId, LeverValue
from ..contracts.interfaces import SimContext
from ..contracts.legislation import Amendment, Bill, DebateExcerpt, LeverChange
from ..contracts.people import Politician
from ..contracts.policy import PolicyLever
from . import prompts
from .agenda import plan_levers
from .alignment import ideology_fit, make_bill_prescore, party_leader_for
from .compiler import expected_changes, relevant_levers
from .util import (
    COMMITTEE_NAMES,
    DOMAIN_COMMITTEE,
    chamber_members,
    committee_id,
    fmt_num,
    settled_levers,
)

MIN_WORDS, MAX_WORDS = 70, 190


class DraftOut(BaseModel):
    title: str = Field(max_length=140)
    summary: str = Field(max_length=320)
    text: str


class AmendItem(BaseModel):
    lever_id: str
    new_value: float
    text: str = Field(default="", max_length=240)


class AmendOut(BaseModel):
    amendments: list[AmendItem] = Field(default_factory=list)


class Excerpt(BaseModel):
    speaker_id: str
    stance: Literal["for", "against", "mixed"]
    text: str = Field(max_length=400)


class DebateOut(BaseModel):
    excerpts: list[Excerpt]


def _unit(lv: PolicyLever) -> str:
    return f" {lv.unit}" if lv.unit else ""


def choose_free_value(
    ctx: SimContext, c: CountryId, sponsor: Politician, lever: PolicyLever, cur: LeverValue, salt: str
) -> LeverValue:
    """Deterministic target for an original bill: a 8-18% of range move in the direction the sponsor's ideology favors."""
    rng = rng_for(ctx.world.seed, f"draft.value.{c}.{salt}.{lever.id}", 0)
    if lever.type == "boolean":
        return not bool(cur)
    if lever.type == "categorical":
        options = [v for v in (lever.allowed_values or []) if v != cur]
        best = max(
            options, key=lambda v: (ideology_fit(sponsor.ideology_vector, [
                LeverChange(lever_id=lever.id, from_value=cur, to_value=v)], ctx.static), v),
        )
        return best
    assert lever.min is not None and lever.max is not None
    span = lever.max - lever.min
    load = sum(sponsor.ideology_vector.get(a, 0.0) * x for a, x in lever.ideology.items())
    direction = 1.0 if load >= 0 else -1.0
    step = span * (0.08 + 0.10 * float(rng.random()))
    cur_f = float(cur)  # type: ignore[arg-type]
    new = min(lever.max, max(lever.min, cur_f + direction * step))
    if abs(new - cur_f) < 1e-9:
        new = min(lever.max, max(lever.min, cur_f - direction * step))
    return round(new, 2 if span < 100 else 0)


def compose_text(
    ctx: SimContext, area: str, rows: list[tuple[PolicyLever, LeverValue, LeverValue, float]]
) -> str:
    lag = int(ctx.static.sim.get("legislature", {}).get("implementation_lag_months", 3))
    parts = [f"Section 1. Purpose. This Act amends national law on {area}.", "Section 2. Provisions."]
    for i, (lv, cur, to, ph) in enumerate(rows, 1):
        verb = "Set" if lv.type != "boolean" else "Switch"
        parts.append(
            f"({chr(96 + i)}) {verb} {lv.name} ({lv.id}) to {fmt_num(to)}{_unit(lv) if lv.type == 'continuous' else ''}, "
            f"currently {fmt_num(cur)}, phased in over {ph:g} years."
        )
    parts.append(
        "Section 3. Administration. The responsible agency shall issue implementing rules within 90 days of "
        "enactment and shall report to the legislature every year on costs, compliance and measured results."
    )
    parts.append(
        f"Section 4. Effective date. This Act takes effect {lag} months after enactment. If any provision is held "
        "invalid, the remaining provisions continue in force."
    )
    return " ".join(parts)


def _rows(
    ctx: SimContext, c: CountryId, bill: Bill, sponsor: Politician
) -> tuple[list[tuple[PolicyLever, LeverValue, LeverValue, float]], list[tuple[PolicyLever, LeverValue]]]:
    settled = settled_levers(ctx, c)
    exp = expected_changes(ctx, c, bill)
    if exp is not None:
        return [(ctx.static.levers[x.lever_id], x.from_value, x.to_value, x.phase_in_years) for x in exp], []
    free = [ctx.static.levers[i] for i in plan_levers(bill) if i in ctx.static.levers]
    return [], [(lv, settled.get(lv.id, lv.baseline_value)) for lv in free]


def states_value(text: str, value: LeverValue) -> bool:
    """Does the text state this value? Accepts 3,600 for 3600, 4.0 for 4, and plain words for option names."""
    if isinstance(value, bool):
        return True  # on/off provisions are worded, not numbered; the compiler checks them
    if isinstance(value, str):
        words = [w for w in value.lower().split("_") if len(w) > 2]
        return any(w in text.lower() for w in words)
    nums = re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d{3})", "", text))
    return any(abs(float(x) - abs(value)) < 0.006 for x in nums)


def with_schedule(text: str, rows: list[tuple[PolicyLever, LeverValue, LeverValue, float]]) -> str:
    """Add a schedule for the planned values the text leaves out. The plan fixed them, so the wording cannot change them."""
    missing = [row for row in rows if not states_value(text, row[2])]
    if not missing:
        return text
    items = "; ".join(
        f"{lv.name} ({lv.id}) to {fmt_num(to)}{_unit(lv) if lv.type == 'continuous' else ''}, phased in over {ph:g} years"
        for lv, _, to, ph in missing
    )
    return f"{text.strip()} Schedule. This Act sets {items}. This schedule controls where the text above differs."


async def draft_bill(ctx: SimContext, c: CountryId, bill: Bill, errors: list[str] | None = None) -> None:
    """Write title, summary and text. Catalog/plan bills carry the exact numbers; original bills choose their own."""
    cs = ctx.country(c)
    sponsor = cs.politicians[bill.sponsor_id]
    rows, free = _rows(ctx, c, bill, sponsor)
    if not rows and not free:  # a redrafted original: work from the levers the text mentions
        free = [(lv, settled_levers(ctx, c).get(lv.id, lv.baseline_value)) for lv in relevant_levers(ctx, c, bill)[:2]]
    chosen: list[tuple[PolicyLever, LeverValue, LeverValue, float]] = list(rows)
    for lv, cur in free:
        chosen.append((lv, cur, choose_free_value(ctx, c, sponsor, lv, cur, f"{bill.id}.{len(bill.history)}"), 1.0))
    area = chosen[0][0].domain.replace("_", " ") if chosen else "national policy"
    repeal = bill.title[len("Repeal of "):] if bill.title.startswith("Repeal of ") else ""

    def fallback() -> DraftOut:
        title = bill.title if rows else (f"{chosen[0][0].name} Act" if chosen else bill.title)
        summary = bill.summary or "; ".join(f"{lv.name} from {fmt_num(a)} to {fmt_num(b)}" for lv, a, b, _ in chosen)
        return DraftOut(title=title[:140], summary=summary[:320], text=compose_text(ctx, area, chosen))

    asked = 0

    def validate(out: DraftOut) -> list[str]:
        """The first draft must state every planned number; later drafts may leave them to the schedule."""
        nonlocal asked
        asked += 1
        errs: list[str] = []
        n = len(out.text.split())
        if not MIN_WORDS <= n <= MAX_WORDS:
            errs.append(f"text has {n} words; write between 80 and 150 words")
        if not out.title.strip():
            errs.append("title is empty")
        if rows:
            for lv, _, to, _ in rows:
                if asked == 1 and not states_value(out.text, to):
                    errs.append(f"text must state the number {fmt_num(to)} for {lv.name}")
        elif not re.search(r"\d", out.text):
            errs.append("text must state concrete numbers")
        return errs

    out = await ctx.llm.complete(
        "bill_drafting", country=c, month=ctx.month, system=prompts.DRAFT_SYSTEM,
        prompt=prompts.draft_prompt(
            ctx, sponsor, bill.title, [(lv, a, b, p) for lv, a, b, p in rows], free, errors, repeal
        ),
        schema=DraftOut, fallback=fallback, validate=validate,
    )
    asked = max(asked, 1)
    if validate(out):  # tolerate a gateway that returned an unchecked answer
        out = fallback()
    bill.title, bill.summary, bill.text = out.title.strip(), out.summary.strip(), with_schedule(out.text.strip(), rows)
    bill.compiled = None


# ---------------------------------------------------------------- markup
def committee_for(ctx: SimContext, c: CountryId, bill: Bill, chamber: Chamber) -> str:
    cs = ctx.country(c)
    if bill.is_budget:
        key = "appropriations"
    else:
        domains: list[str] = []
        for e in (ctx.static.catalog[r] for r in bill.catalog_refs if r in ctx.static.catalog):
            domains.append(e.domain)
        exp = expected_changes(ctx, c, bill) or []
        domains += [ctx.static.levers[x.lever_id].domain for x in exp]
        domains += [ctx.static.levers[i].domain for i in plan_levers(bill) if i in ctx.static.levers]
        key = DOMAIN_COMMITTEE.get(max(set(domains), key=lambda d: (domains.count(d), d)), "rules") if domains else "rules"
    cid = committee_id(chamber, key)
    if cid not in cs.institutions.committees:
        for k in COMMITTEE_NAMES:
            if committee_id(chamber, k) in cs.institutions.committees:
                return committee_id(chamber, k)
    return cid


def _same_sentence(text: str, lever: PolicyLever, old: LeverValue, new: LeverValue) -> str | None:
    pat = re.compile(rf"(\({re.escape(lever.id)}\)\s+to\s+){re.escape(fmt_num(old))}(?![\d])")
    if pat.search(text):
        return pat.sub(lambda m: m.group(1) + fmt_num(new), text, count=1)
    return None


async def committee_markup(ctx: SimContext, c: CountryId, bill: Bill, chamber: Chamber) -> list[Amendment]:
    """0-2 amendments that adjust a number within the lever's bounds. A committee majority adopts each one."""
    cs = ctx.country(c)
    committee = cs.institutions.committees.get(committee_for(ctx, c, bill, chamber))
    if committee is None:
        return []
    members = [cs.politicians[m] for m in committee.member_ids if m in cs.politicians]
    exp = expected_changes(ctx, c, bill)
    changes = exp if exp is not None else (bill.compiled.lever_changes if bill.compiled else [])
    rows = [
        (ctx.static.levers[x.lever_id], x) for x in changes
        if ctx.static.levers[x.lever_id].type == "continuous"
    ]
    if not rows or not members:
        return []
    by_id = {lv.id: (lv, x) for lv, x in rows}

    def allowed(lv: PolicyLever, x: LeverChange) -> tuple[float, float]:
        """Same direction as the bill, 25% to 175% of its size, inside the lever's bounds."""
        assert lv.min is not None and lv.max is not None
        a, d = float(x.from_value), float(x.to_value) - float(x.from_value)  # type: ignore[arg-type]
        lo, hi = sorted((a + 0.25 * d, a + 1.75 * d))
        return max(lo, lv.min), min(hi, lv.max)

    def check(item: AmendItem) -> str | None:
        got = by_id.get(item.lever_id)
        if got is None:
            return f"{item.lever_id} is not a lever of this bill"
        lv, x = got
        lo, hi = allowed(lv, x)
        if x.to_value == x.from_value or not lo - 0.01 <= item.new_value <= hi + 0.01:
            return f"{item.lever_id}: {fmt_num(item.new_value)} is not between {fmt_num(lo)} and {fmt_num(hi)}"
        return None

    def validate(out: AmendOut) -> list[str]:
        errs = [e for e in (check(i) for i in out.amendments) if e]
        if len(out.amendments) > 2:
            errs.append("at most 2 amendments")
        return errs

    def fallback() -> AmendOut:
        rng = rng_for(ctx.world.seed, f"markup.{c}.{bill.id}.{chamber}.{len(bill.amendments)}", 0)
        if float(rng.random()) > 0.35:
            return AmendOut()
        lv, x = rows[int(rng.integers(0, len(rows)))]
        ratio = (0.5, 0.75, 1.25)[int(rng.integers(0, 3))]
        assert lv.min is not None and lv.max is not None
        a, b = float(x.from_value), float(x.to_value)  # type: ignore[arg-type]
        v = round(min(lv.max, max(lv.min, a + (b - a) * ratio)), 2)
        return AmendOut(amendments=[AmendItem(lever_id=lv.id, new_value=v, text="Adjusts the size of the change.")])

    out = await ctx.llm.complete(
        "committee_amendment", country=c, month=ctx.month, system=prompts.AMEND_SYSTEM,
        prompt=prompts.amend_prompt(ctx, bill, [(lv, x.to_value, allowed(lv, x)) for lv, x in rows], members),
        schema=AmendOut, fallback=fallback, validate=validate,
    )
    items = [i for i in out.amendments if check(i) is None][:2]
    done: list[Amendment] = []
    for item in items:
        lv, x = by_id[item.lever_id]
        old_change = x.model_copy()
        new_change = x.model_copy(update={"to_value": round(item.new_value, 4)})
        yea = 0
        gains: list[tuple[float, str]] = []
        for m in members:
            gain = ideology_fit(m.ideology_vector, [new_change], ctx.static) - ideology_fit(
                m.ideology_vector, [old_change], ctx.static
            )
            yea += gain > 0
            gains.append((gain, m.id))
        adopted = yea * 2 > len(members)
        sponsor_id = max(gains, key=lambda g: (g[0] if adopted else -g[0], g[1]))[1]
        am = Amendment(
            id=f"{bill.id}-A{len(bill.amendments) + 1}", sponsor_id=sponsor_id,
            text=f"[lever_id={lv.id} to_value={fmt_num(item.new_value)}] {item.text or 'Adjusts the number.'}",
            adopted=adopted, month=ctx.month, chamber=chamber,
        )
        bill.amendments.append(am)
        if adopted:
            new_text = _same_sentence(bill.text, lv, x.to_value, item.new_value)
            amend_sentence = (
                f" Amendment adopted: {lv.name} ({lv.id}) is set to {fmt_num(item.new_value)}{_unit(lv)} instead of "
                f"{fmt_num(x.to_value)}."
            )
            bill.text = (new_text or bill.text) + amend_sentence
            bill.compiled = None
            exp2 = expected_changes(ctx, c, bill)
            if exp2 is not None:
                changes = exp2
                by_id[lv.id] = (lv, next(y for y in exp2 if y.lever_id == lv.id))
        done.append(am)
    return done


# ---------------------------------------------------------------- debate
async def floor_debate(ctx: SimContext, c: CountryId, bill: Bill, chamber: Chamber) -> None:
    cs = ctx.country(c)
    members = chamber_members(cs, chamber)
    if len(members) < 3:
        return
    ps = make_bill_prescore(ctx, c, bill, label="debate", leader_id=party_leader_for(ctx, c, chamber))
    probs = {m.id: ps(m) for m in members}
    pro = max(members, key=lambda m: (probs[m.id], m.id))
    con = min((m for m in members if m.id != pro.id), key=lambda m: (probs[m.id], m.id))
    mid = min((m for m in members if m.id not in (pro.id, con.id)), key=lambda m: (abs(probs[m.id] - 0.5), m.id))
    speakers = [(pro, "for"), (mid, "mixed"), (con, "against")]
    ids = {m.id for m, _ in speakers}

    def fallback() -> DebateOut:
        ex: list[Excerpt] = []
        for m, side in speakers:
            f = ctx.static.factions.get(m.faction)
            topic = f.priorities[sum(map(ord, m.id)) % len(f.priorities)] if f and f.priorities else "my district"
            text = {
                "for": f"I support this bill because it advances {topic}, and its provisions are clear about what changes.",
                "against": f"I oppose this bill; it does not do enough for {topic} and its costs deserve a closer look.",
                "mixed": f"Parts of this bill have merit, but I want to see how it affects {topic} before I decide.",
            }[side]
            ex.append(Excerpt(speaker_id=m.id, stance=side, text=text))  # type: ignore[arg-type]
        return DebateOut(excerpts=ex)

    def validate(out: DebateOut) -> list[str]:
        errs = [f"unknown speaker {e.speaker_id}" for e in out.excerpts if e.speaker_id not in ids]
        if not 2 <= len(out.excerpts) <= 3:
            errs.append("write 2 or 3 excerpts")
        return errs

    out = await ctx.llm.complete(
        "legislator_vote", country=c, month=ctx.month, system=prompts.DEBATE_SYSTEM,
        prompt=prompts.debate_prompt(ctx, bill, speakers), schema=DebateOut, fallback=fallback, validate=validate,
    )
    if validate(out):
        out = fallback()
    bill.debate = [
        DebateExcerpt(
            speaker_id=e.speaker_id, speaker_name=cs.politicians[e.speaker_id].name,
            faction=cs.politicians[e.speaker_id].faction, stance=e.stance, text=e.text,
        )
        for e in out.excerpts
    ]
