"""January: swear in the winners of last November.

Pending winners live inside the general-phase ElectionResult (`races`) and, for challengers, as Politician records with
role 'former' until they take office; both are part of CountryState, so a saved and reloaded run loses nothing between
November and January. Idempotent: results are matched by month (election month + 2 = this January).
"""

from ..clock.calendar import month_of_year
from ..contracts.common import CountryId
from ..contracts.institutions import ElectionResult, RaceResult
from ..contracts.interfaces import SimContext
from ..contracts.people import Politician
from ..contracts.world import CountryState
from .util import (
    HOUSE_TERM_MONTHS,
    PRESIDENT_SEAT,
    PRESIDENT_TERM_MONTHS,
    SENATE_TERM_MONTHS,
    VICE_PRESIDENT_SEAT,
    faction_balance,
    pending_results,
)


def _term_end(kind: str, seat: str, election_month: int) -> tuple[str, int]:
    """(new role, last month of the new term). Terms start the January after the November election."""
    if seat == PRESIDENT_SEAT:
        return "president", election_month + 1 + PRESIDENT_TERM_MONTHS
    if seat == VICE_PRESIDENT_SEAT:
        return "vice_president", election_month + 1 + PRESIDENT_TERM_MONTHS
    if kind == "senate":
        return "senator", election_month + 1 + SENATE_TERM_MONTHS
    return "representative", election_month + 1 + HOUSE_TERM_MONTHS


def _holder(cs: CountryState, seat: str) -> Politician | None:
    if seat == PRESIDENT_SEAT:
        return cs.politicians.get(cs.institutions.president_id or "")
    if seat == VICE_PRESIDENT_SEAT:
        return cs.politicians.get(cs.institutions.vice_president_id or "")
    for p in cs.politicians.values():
        if p.role in ("representative", "senator") and p.district_profile.name == seat:
            return p
    return None


def _referenced_ids(cs: CountryState, month: int) -> set[str]:
    """Politician ids other records still point at (so former members are kept only when referenced)."""
    ids: set[str] = set()
    inst = cs.institutions
    ids.update(x for x in (inst.president_id, inst.vice_president_id) if x)
    ids.update(inst.leadership.values())
    for cm in inst.committees.values():
        ids.update(cm.member_ids)
        if cm.chair_id:
            ids.add(cm.chair_id)
    for b in cs.bills.values():
        ids.add(b.sponsor_id)
        ids.update(b.cosponsors)
    for j in cs.justices.values():
        ids.add(j.appointed_by)
    for v in cs.votes.values():
        ids.update(v.member_votes)
    for e in pending_results(cs, month):
        ids.update(r.winner_id for r in e.races)
    for o in cs.executive_orders.values():
        ids.add(o.president_id)
    return ids


def prune_former(cs: CountryState, month: int) -> list[str]:
    """Delete former members nothing references. Returns the removed ids."""
    keep = _referenced_ids(cs, month)
    gone = sorted(p.id for p in cs.politicians.values() if p.role == "former" and p.id not in keep)
    for pid in gone:
        del cs.politicians[pid]
    return gone


def _detach_from_congress(cs: CountryState) -> None:
    seated = {p.id for p in cs.politicians.values() if p.role in ("representative", "senator")}
    inst = cs.institutions
    for key in [k for k, v in inst.leadership.items() if v not in seated]:
        del inst.leadership[key]
    for cm in inst.committees.values():
        cm.member_ids = [m for m in cm.member_ids if m in seated]
        if cm.chair_id is not None and cm.chair_id not in seated:
            cm.chair_id = None


def _apply_race(cs: CountryState, result: ElectionResult, race: RaceResult, changed: dict[str, Politician]) -> str | None:
    winner = cs.politicians.get(race.winner_id)
    if winner is None:
        return None
    role, ends = _term_end(result.kind, race.seat, result.month)
    holder = _holder(cs, race.seat)
    inst = cs.institutions
    if holder is not None and holder.id == winner.id:
        winner.terms_served += 1
        winner.term_ends_month = ends
        changed[winner.id] = winner
        return f"{winner.name} begins another term"
    if holder is not None and holder.role == _old_role(race.seat, result.kind):
        holder.role = "former"
        changed[holder.id] = holder
    winner.role = role  # type: ignore[assignment]
    winner.term_ends_month = ends
    winner.terms_served = 1 if role in ("president", "vice_president") else winner.terms_served + 1
    if role == "senator":
        winner.senate_class = (holder.senate_class if holder is not None else None) or winner.senate_class
    if role == "president":
        inst.president_id = winner.id
    elif role == "vice_president":
        inst.vice_president_id = winner.id
    changed[winner.id] = winner
    return f"{winner.name} takes office ({role.replace('_', ' ')}, {race.seat})"


def _old_role(seat: str, kind: str) -> str:
    if seat == PRESIDENT_SEAT:
        return "president"
    if seat == VICE_PRESIDENT_SEAT:
        return "vice_president"
    return "senator" if kind == "senate" else "representative"


async def begin_terms(ctx: SimContext, c: CountryId) -> None:
    cs = ctx.country(c)
    cal = ctx.static.sim.get("calendar", {})
    if month_of_year(ctx.month) != int(cal.get("inauguration_month", 1)):
        return
    changed: dict[str, Politician] = {}
    if ctx.month > 1:
        for p in cs.politicians.values():
            if p.role != "former" or p.term_ends_month is None:
                p.age += 1
                changed[p.id] = p
    notes: list[str] = []
    president_changed = False
    for result in pending_results(cs, ctx.month):
        for race in sorted(result.races, key=lambda r: (r.seat != PRESIDENT_SEAT, r.seat)):
            note = _apply_race(cs, result, race, changed)
            if note:
                notes.append(note)
            if race.seat == PRESIDENT_SEAT:
                president_changed = True
    if notes:
        _detach_from_congress(cs)
    removed = prune_former(cs, ctx.month)
    for pid in removed:
        changed.pop(pid, None)
    cs.factions_balance = faction_balance(cs)
    if changed:
        ctx.emit("politicians.updated", {"politicians": changed}, c)
    ctx.emit("institutions.updated", {"institutions": cs.institutions, "factions_balance": cs.factions_balance}, c)
    if president_changed and cs.institutions.president_id:
        pres = cs.politicians[cs.institutions.president_id]
        ctx.emit(
            "headline",
            {"text": f"{pres.name} is sworn in as president of {cs.name}", "kind": "inauguration", "ref_id": pres.id}, c,
        )
    elif notes:
        ctx.emit("headline", {"text": f"{cs.name}: {len(notes)} members begin new terms in Congress", "kind": "terms"}, c)
