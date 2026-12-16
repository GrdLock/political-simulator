"""Monthly legislative state machine. All state lives on the bills (stage, history, amendments), so a run restored from
a snapshot continues exactly where it stopped.

Typical path, with seeded 0-1 month delays between steps:
drafted -> introduced -> referred -> committee_markup -> committee_vote -> scheduled -> floor_debate -> floor_vote ->
other_chamber (committee, floor) -> [conference] -> presented -> signed | vetoed -> [override_vote] -> enacted.
Most bills die earlier: a chair who never schedules a hearing, a failed committee or floor vote, a failed cloture
vote, a sustained veto, or the end of the Congress."""

import math

from ..clock.activity import activity
from ..common.rng import rng_for
from ..contracts.common import Chamber, CountryId
from ..contracts.interfaces import SimContext
from ..contracts.legislation import Bill, Law, LeverChange
from . import budget
from .agenda import run_strategy
from .alignment import make_bill_prescore, party_leader_for
from .compiler import compile_bill, same_value
from .drafting import committee_for, committee_markup, draft_bill, floor_debate
from .floor import bill_vote
from .organize import organize_congress
from .presentment import decide
from .util import (
    TERMINAL,
    current_chamber,
    history_count,
    kill,
    last_event,
    other_chamber,
    set_stage,
    settled_levers,
    year_index,
)
from .votes import flush_politicians

MAX_STEPS_PER_MONTH = 10
CAP_WAIT_MONTHS = 6
MAX_CLOTURE_TRIES = 2
MAX_RETURNS = 2


def _delay(ctx: SimContext, c: CountryId, bill: Bill, lo: int, hi: int) -> int:
    if bill.is_budget:
        return 0
    return int(rng_for(ctx.world.seed, f"legis.delay.{c}.{bill.id}.{len(bill.history)}", 0).integers(lo, hi + 1))


def _floor_count(ctx: SimContext, c: CountryId) -> int:
    """Bills that reached the floor in the last 12 months (a sliding window, so the cap does not burst at New Year)."""
    return sum(
        1 for b in ctx.country(c).bills.values()
        if not b.is_budget and any(h.stage == "floor_debate" and ctx.month - h.month < 12 for h in b.history)
    )


def _threshold_for_cloture(ctx: SimContext, c: CountryId) -> float:
    cs = ctx.country(c)
    v = cs.levers.get("gov_filibuster_threshold", settled_levers(ctx, c).get("gov_filibuster_threshold", 60.0))
    return float(v) / 100.0  # type: ignore[arg-type]


def expire_congress(ctx: SimContext, c: CountryId) -> None:
    """At the start of a new two-year Congress bills that never reached the floor lapse."""
    if ctx.month <= 1 or (ctx.month - 1) % 24 != 0:
        return
    for b in sorted(ctx.country(c).bills.values(), key=lambda x: x.id):
        if b.stage in ("drafted", "introduced", "referred", "committee_markup", "committee_vote", "scheduled"):
            kill(ctx, c, b, "Expired at the end of the Congress without reaching the floor.")


# ------------------------------------------------------------------ enactment
async def enact(ctx: SimContext, c: CountryId, bill: Bill) -> Law | None:
    cs = ctx.country(c)
    compiled = bill.compiled
    settled = settled_levers(ctx, c)
    changes: list[LeverChange] = []
    if compiled is not None:
        for ch in compiled.lever_changes:
            cur = settled.get(ch.lever_id, ch.from_value)
            if not same_value(cur, ch.to_value):
                changes.append(ch.model_copy(update={"from_value": cur}))
    if not changes:
        kill(ctx, c, bill, "Moot: the policy levers it sets were already in force at enactment.")
        return None
    lag = int(ctx.static.sim.get("legislature", {}).get("implementation_lag_months", 3))
    law = Law(
        id=ctx.new_id(c, "law", cs.laws), country=c, bill_id=bill.id, source="bill", title=bill.title,
        summary=bill.summary, text=bill.text, enacted_month=ctx.month, effective_month=ctx.month + lag,
        lever_changes=changes, budget_impact_estimate=compiled.budget_impact_estimate if compiled else 0.0,
        constitutional_tags=list(bill.constitutional_tags),
    )
    set_stage(ctx, c, bill, "enacted", note=f"Law {law.id}")
    cs.laws[law.id] = law
    ctx.emit("law.updated", {"law": law, "change": "enacted"}, c)
    ctx.emit("headline", {"text": f"{bill.title} becomes law", "kind": "law", "ref_id": law.id}, c)
    _mark_repealed(ctx, c, law)
    if bill.is_budget:
        budget.budget_enacted(ctx, c, bill)
    return law


def _mark_repealed(ctx: SimContext, c: CountryId, new: Law) -> None:
    """A law whose every provision is set back to its old value by `new` is marked repealed (and ends once the
    reversal has finished phasing in)."""
    cs = ctx.country(c)
    by_lever = {x.lever_id: x for x in new.lever_changes}
    for old in sorted(cs.laws.values(), key=lambda x: x.id):
        if old.id == new.id or old.status != "active" or old.source != "bill":
            continue
        live = [x for x in old.lever_changes if x.struck_month is None]
        if not live:
            continue
        ok = True
        for x in live:
            n = by_lever.get(x.lever_id)
            lv = ctx.static.levers.get(x.lever_id)
            if n is None or lv is None:
                ok = False
                break
            if lv.type == "continuous":
                span = float((lv.max or 0.0) - (lv.min or 0.0))
                ok = abs(float(n.to_value) - float(x.from_value)) <= 0.01 * span  # type: ignore[arg-type]
            else:
                ok = n.to_value == x.from_value
            if not ok:
                break
        if ok:
            phase = max(x.phase_in_years for x in new.lever_changes)
            old.status = "repealed"
            old.ended_month = new.effective_month + int(math.ceil(phase * 12))
            ctx.emit("law.updated", {"law": old, "change": "repealed"}, c)


# ------------------------------------------------------------------ stage handlers
async def _introduce(ctx: SimContext, c: CountryId, bill: Bill) -> bool:
    cap = int(ctx.static.sim.get("legislature", {}).get("drafts_per_year", 14))
    y = year_index(ctx.month)
    n = sum(
        1 for b in ctx.country(c).bills.values() if not b.is_budget and b is not bill
        for h in b.history if h.stage == "introduced" and year_index(h.month) == y
    )
    if not bill.is_budget and n >= cap:
        kill(ctx, c, bill, "Drafting capacity for the year was used up.")
        return True
    if not bill.text:
        async with activity(f"Country {c}: drafting {bill.title}"):
            await draft_bill(ctx, c, bill)
    bill.introduced_month = ctx.month
    set_stage(ctx, c, bill, "introduced", bill.origin_chamber)
    return True


def _committee(ctx: SimContext, c: CountryId, bill: Bill, chamber: Chamber):  # noqa: ANN202
    return ctx.country(c).institutions.committees.get(committee_for(ctx, c, bill, chamber))


async def _refer(ctx: SimContext, c: CountryId, bill: Bill) -> bool:
    ch = bill.origin_chamber
    cid = committee_for(ctx, c, bill, ch)
    bill.committee = cid
    com = ctx.country(c).institutions.committees.get(cid)
    set_stage(ctx, c, bill, "referred", ch, com.name if com else cid)
    return True


async def _hearing(ctx: SimContext, c: CountryId, bill: Bill, dirty: set[str]) -> bool:
    """The chair decides whether the bill gets a hearing; then the committee marks it up."""
    cs = ctx.country(c)
    ch = bill.origin_chamber
    com = _committee(ctx, c, bill, ch)
    if com is not None and com.chair_id in cs.politicians and not bill.is_budget:
        chair = cs.politicians[com.chair_id]
        ps = make_bill_prescore(ctx, c, bill, label="gate", leader_id=party_leader_for(ctx, c, ch))
        p_gate = 0.5 * min(1.0, max(0.0, 2.5 * ps(chair) - 0.9))  # most bills never get a hearing
        r = float(rng_for(ctx.world.seed, f"legis.gate.{c}.{bill.id}", 0).random())
        if r > p_gate:
            kill(ctx, c, bill, f"The {com.name} chair did not schedule a hearing.", ch)
            return True
    async with activity(f"Country {c}: committee markup of {bill.title}"):
        ams = await committee_markup(ctx, c, bill, ch)
    adopted = sum(1 for a in ams if a.adopted)
    set_stage(ctx, c, bill, "committee_markup", ch, f"{len(ams)} proposed, {adopted} adopted")
    return True


async def _committee_vote(ctx: SimContext, c: CountryId, bill: Bill, dirty: set[str]) -> bool:
    ch = bill.origin_chamber
    if last_event(bill).note.startswith("returned"):
        errs = bill.compiled.validation_errors if bill.compiled else []
        async with activity(f"Country {c}: redrafting {bill.title}"):
            await draft_bill(ctx, c, bill, errs)
    com = _committee(ctx, c, bill, ch)
    members = list(com.member_ids) if com else None
    v = await bill_vote(
        ctx, c, bill, chamber=ch, stage="committee", subject=f"Report {bill.title} to the floor", threshold=0.5,
        members=members, dirty=dirty,
    )
    if v.result == "failed":
        kill(ctx, c, bill, f"Failed in committee ({v.yeas}-{v.nays}).", ch)
        return True
    set_stage(ctx, c, bill, "committee_vote", ch, f"reported {v.yeas}-{v.nays}")
    return True


async def _schedule(ctx: SimContext, c: CountryId, bill: Bill, age: int) -> bool:
    cfg = ctx.static.sim.get("legislature", {})
    if not bill.is_budget and _floor_count(ctx, c) >= int(cfg.get("floor_bills_per_year", 8)):
        if age >= CAP_WAIT_MONTHS:
            kill(ctx, c, bill, "Left off the floor calendar; the session ran out of floor time.", bill.origin_chamber)
            return True
        return False
    set_stage(ctx, c, bill, "floor_debate", bill.origin_chamber)
    if not bill.debate:
        async with activity(f"Country {c}: floor debate on {bill.title}"):
            await floor_debate(ctx, c, bill, bill.origin_chamber)
        ctx.emit("bill.updated", {"bill": bill}, c)
    return True


async def _return_to_committee(ctx: SimContext, c: CountryId, bill: Bill, errs: list[str]) -> bool:
    ch = current_chamber(bill)
    if history_count(bill, note_prefix="returned") >= MAX_RETURNS:
        kill(ctx, c, bill, "Could not be reduced to enforceable provisions: " + "; ".join(errs)[:200], ch)
        return True
    set_stage(ctx, c, bill, "committee_markup", ch, "returned to committee: " + "; ".join(errs)[:240])
    return True


async def _prepare_floor(ctx: SimContext, c: CountryId, bill: Bill) -> bool:
    """Compile (or recompile after amendments) before members vote, so the cost is known."""
    if bill.compiled is None:
        async with activity(f"Country {c}: compiling {bill.title}"):
            await compile_bill(ctx, c, bill)
    assert bill.compiled is not None
    if bill.compiled.validation_errors:
        if bill.catalog_refs:
            kill(ctx, c, bill, "Moot: its provisions no longer change any lever.", current_chamber(bill))
            return True
        return await _return_to_committee(ctx, c, bill, bill.compiled.validation_errors)
    set_stage(ctx, c, bill, "floor_vote", bill.origin_chamber)
    return True


async def _cloture_and_vote(
    ctx: SimContext, c: CountryId, bill: Bill, ch: Chamber, dirty: set[str], *, subject: str
) -> tuple[str, int, int]:
    """Returns ('passed' | 'failed' | 'blocked', yeas, nays); 'blocked' means cloture failed."""
    if ch == "senate" and not bill.is_budget:
        thr = _threshold_for_cloture(ctx, c)
        if thr > 0.5 + 1e-9:
            cv = await bill_vote(
                ctx, c, bill, chamber=ch, stage="cloture", subject=f"Cloture on {bill.title}", threshold=thr, dirty=dirty
            )
            if cv.result == "failed":
                return "blocked", cv.yeas, cv.nays
    v = await bill_vote(ctx, c, bill, chamber=ch, stage="floor", subject=subject, threshold=0.5, dirty=dirty)
    return ("passed" if v.result == "passed" else "failed"), v.yeas, v.nays


async def _origin_floor(ctx: SimContext, c: CountryId, bill: Bill, dirty: set[str]) -> bool:
    ch = bill.origin_chamber
    res, y, n = await _cloture_and_vote(ctx, c, bill, ch, dirty, subject=f"Passage of {bill.title}")
    if res == "blocked":
        if history_count(bill, note_prefix="cloture failed") + 1 >= MAX_CLOTURE_TRIES:
            kill(ctx, c, bill, "Blocked in the Senate: cloture failed.", ch)
        else:
            set_stage(ctx, c, bill, "scheduled", ch, "cloture failed")
        return True
    if res == "failed":
        kill(ctx, c, bill, f"Failed on the {ch} floor ({y}-{n}).", ch)
        ctx.emit("headline", {"text": f"{bill.title} fails in the {ch.title()}", "kind": "bill", "ref_id": bill.id}, c)
        return True
    set_stage(ctx, c, bill, "other_chamber", other_chamber(ch), f"received after passing {y}-{n}")
    return True


async def _other_chamber(ctx: SimContext, c: CountryId, bill: Bill, dirty: set[str], age: int) -> bool:
    note = last_event(bill).note
    ch = last_event(bill).chamber or other_chamber(bill.origin_chamber)
    if note.startswith("received"):
        if age < _delay(ctx, c, bill, 1, 1):
            return False
        async with activity(f"Country {c}: {ch} committee markup of {bill.title}"):
            ams = await committee_markup(ctx, c, bill, ch)
        com = _committee(ctx, c, bill, ch)
        v = await bill_vote(
            ctx, c, bill, chamber=ch, stage="committee", subject=f"Report {bill.title} to the {ch} floor",
            threshold=0.5, members=list(com.member_ids) if com else None, dirty=dirty,
        )
        if v.result == "failed":
            kill(ctx, c, bill, f"Failed in the {ch} committee ({v.yeas}-{v.nays}).", ch)
            return True
        set_stage(ctx, c, bill, "other_chamber", ch, f"reported {v.yeas}-{v.nays}; {sum(a.adopted for a in ams)} amendments adopted")
        return True
    # floor in the second chamber
    if bill.compiled is None:
        async with activity(f"Country {c}: compiling {bill.title}"):
            await compile_bill(ctx, c, bill)
    assert bill.compiled is not None
    if bill.compiled.validation_errors:
        kill(ctx, c, bill, "Amendments left the bill without enforceable provisions.", ch)
        return True
    res, y, n = await _cloture_and_vote(ctx, c, bill, ch, dirty, subject=f"Passage of {bill.title} in the {ch}")
    if res == "blocked":
        if history_count(bill, note_prefix="cloture failed") + 1 >= MAX_CLOTURE_TRIES:
            kill(ctx, c, bill, "Blocked in the Senate: cloture failed.", ch)
        else:
            set_stage(ctx, c, bill, "other_chamber", ch, "cloture failed")
        return True
    if res == "failed":
        kill(ctx, c, bill, f"Failed on the {ch} floor ({y}-{n}).", ch)
        ctx.emit("headline", {"text": f"{bill.title} fails in the {ch.title()}", "kind": "bill", "ref_id": bill.id}, c)
        return True
    if any(a.adopted and a.chamber == ch for a in bill.amendments):
        set_stage(ctx, c, bill, "conference", None, "texts differ; conference committee appointed")
    else:
        set_stage(ctx, c, bill, "presented", None, f"passed {ch} {y}-{n}")
    return True


async def _conference(ctx: SimContext, c: CountryId, bill: Bill, dirty: set[str]) -> bool:
    for ch in ("house", "senate"):
        v = await bill_vote(
            ctx, c, bill, chamber=ch, stage="floor", subject=f"Conference report on {bill.title}", threshold=0.5,  # type: ignore[arg-type]
            label=f"conference.{ch}", dirty=dirty,
        )
        if v.result == "failed":
            kill(ctx, c, bill, f"Conference report failed in the {ch} ({v.yeas}-{v.nays}).", ch)  # type: ignore[arg-type]
            return True
    set_stage(ctx, c, bill, "presented", None, "conference report adopted by both chambers")
    return True


async def _present(ctx: SimContext, c: CountryId, bill: Bill) -> bool:
    async with activity(f"Country {c}: presidential decision on {bill.title}"):
        d = await decide(ctx, c, bill)
    msg = d.message.strip()
    if d.decision == "sign":
        set_stage(ctx, c, bill, "signed", None, msg)
        await enact(ctx, c, bill)
    else:
        set_stage(ctx, c, bill, "vetoed", None, msg)
        ctx.emit("headline", {"text": f"President vetoes {bill.title}", "kind": "veto", "ref_id": bill.id}, c)
    return True


async def _override(ctx: SimContext, c: CountryId, bill: Bill, dirty: set[str]) -> bool:
    thr = float(ctx.static.sim.get("legislature", {}).get("override_share", 0.6667))
    set_stage(ctx, c, bill, "override_vote", None)
    for ch in ("house", "senate"):
        v = await bill_vote(
            ctx, c, bill, chamber=ch, stage="override", subject=f"Override the veto of {bill.title}", threshold=thr,  # type: ignore[arg-type]
            dirty=dirty,
        )
        if v.result == "failed":
            kill(ctx, c, bill, f"Veto sustained: override failed in the {ch} ({v.yeas}-{v.nays}).", ch)  # type: ignore[arg-type]
            ctx.emit("headline", {"text": f"Veto of {bill.title} is sustained", "kind": "veto", "ref_id": bill.id}, c)
            return True
    await enact(ctx, c, bill)
    return True


async def step_bill(ctx: SimContext, c: CountryId, bill: Bill, dirty: set[str]) -> bool:
    """Advance one bill by at most one step. Returns False when it has to wait."""
    st = bill.stage
    h = last_event(bill)
    age = ctx.month - h.month
    if st == "drafted":
        return await _introduce(ctx, c, bill) if ctx.month >= bill.introduced_month else False
    if st == "introduced":
        return await _refer(ctx, c, bill) if age >= _delay(ctx, c, bill, 1, 1) else False
    if st == "referred":
        return await _hearing(ctx, c, bill, dirty) if age >= _delay(ctx, c, bill, 0, 1) else False
    if st == "committee_markup":
        return await _committee_vote(ctx, c, bill, dirty) if age >= _delay(ctx, c, bill, 1, 1) else False
    if st == "committee_vote":
        set_stage(ctx, c, bill, "scheduled", bill.origin_chamber, "Rules committee placed it on the calendar")
        return True
    if st == "scheduled":
        return await _schedule(ctx, c, bill, age) if age >= _delay(ctx, c, bill, 1, 1) else False
    if st == "floor_debate":
        return await _prepare_floor(ctx, c, bill)
    if st == "floor_vote":
        return await _origin_floor(ctx, c, bill, dirty)
    if st == "other_chamber":
        if not h.note.startswith("received") and age < _delay(ctx, c, bill, 0, 1):
            return False
        return await _other_chamber(ctx, c, bill, dirty, age)
    if st == "conference":
        return await _conference(ctx, c, bill, dirty) if age >= _delay(ctx, c, bill, 1, 1) else False
    if st == "presented":
        return await _present(ctx, c, bill) if age >= _delay(ctx, c, bill, 1, 1) else False
    if st == "vetoed":
        return await _override(ctx, c, bill, dirty) if age >= 1 else False
    return False


async def run_month(ctx: SimContext, c: CountryId) -> None:
    cs = ctx.country(c)
    if not any(p.role in ("representative", "senator") for p in cs.politicians.values()):
        return
    if not cs.institutions.committees:
        await organize_congress(ctx, c)
    dirty: set[str] = set()
    expire_congress(ctx, c)
    await run_strategy(ctx, c)
    budget.maybe_start_budget(ctx, c)
    for bill in sorted(cs.bills.values(), key=lambda b: b.id):
        for _ in range(MAX_STEPS_PER_MONTH):
            if bill.stage in TERMINAL or not await step_bill(ctx, c, bill, dirty):
                break
    await budget.check_shutdown(ctx, c, dirty)
    flush_politicians(ctx, c, dirty)
