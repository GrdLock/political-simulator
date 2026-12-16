"""Small shared helpers for the legislature: calendar math, chamber membership, stage bookkeeping, number text."""

from collections.abc import Mapping

from ..common.levers import effective_levers
from ..contracts.common import Chamber, CountryId, LeverValue
from ..contracts.interfaces import SimContext
from ..contracts.legislation import Bill, BillStage, StageEvent
from ..contracts.people import Politician
from ..contracts.world import CountryState

TERMINAL: frozenset[str] = frozenset({"enacted", "died"})

COMMITTEE_NAMES: dict[str, tuple[str, str]] = {
    "ways_means": ("Ways and Means", "Finance"),
    "appropriations": ("Appropriations", "Appropriations"),
    "health": ("Health", "Health"),
    "judiciary": ("Judiciary", "Judiciary"),
    "commerce_labor": ("Commerce and Labor", "Commerce and Labor"),
    "energy_environment": ("Energy and Environment", "Energy and Environment"),
    "education": ("Education", "Education"),
    "rules": ("Rules", "Rules"),
}

DOMAIN_COMMITTEE: dict[str, str] = {
    "taxes": "ways_means", "spending": "appropriations", "healthcare": "health",
    "criminal_justice": "judiciary", "civil_liberties": "judiciary", "guns": "judiciary",
    "minimum_wage": "commerce_labor", "labor": "commerce_labor", "business_regulation": "commerce_labor",
    "safety_net": "commerce_labor", "environment_energy": "energy_environment",
    "housing_zoning": "energy_environment", "education": "education", "government_structure": "rules",
    "monetary": "rules",
}


def year_index(month: int) -> int:
    """0-based sim-year of a 1-based month."""
    return (month - 1) // 12


def month_of_year(month: int) -> int:
    return (month - 1) % 12 + 1


def other_chamber(ch: Chamber) -> Chamber:
    return "senate" if ch == "house" else "house"


def chamber_members(cs: CountryState, chamber: Chamber) -> list[Politician]:
    role = "representative" if chamber == "house" else "senator"
    return sorted((p for p in cs.politicians.values() if p.role == role), key=lambda p: p.id)


def committee_id(chamber: Chamber, key: str) -> str:
    return f"{chamber}_{key}"


def committee_key(cid: str) -> str:
    return cid.split("_", 1)[1] if "_" in cid else cid


def settled_levers(ctx: SimContext, c: CountryId) -> dict[str, LeverValue]:
    """Lever values once every enacted law has finished phasing in. Bills are written against this state."""
    cs = ctx.country(c)
    laws = [x for x in cs.laws.values() if x.ended_month is None or x.ended_month > ctx.month]
    return effective_levers(ctx.static.baseline_levers, laws, 10**6)


def set_stage(
    ctx: SimContext, c: CountryId, bill: Bill, stage: BillStage, chamber: Chamber | None = None, note: str = "",
    emit: bool = True,
) -> None:
    bill.stage = stage
    bill.history.append(StageEvent(stage=stage, month=ctx.month, chamber=chamber, note=note))
    if emit:
        ctx.emit("bill.updated", {"bill": bill}, c)


def kill(ctx: SimContext, c: CountryId, bill: Bill, reason: str, chamber: Chamber | None = None) -> None:
    bill.died_reason = reason
    set_stage(ctx, c, bill, "died", chamber, reason)


def last_event(bill: Bill) -> StageEvent:
    return bill.history[-1]


def history_count(bill: Bill, *, stage: str | None = None, note_prefix: str = "") -> int:
    return sum(
        1 for h in bill.history if (stage is None or h.stage == stage) and h.note.startswith(note_prefix)
    )


def current_chamber(bill: Bill) -> Chamber:
    for h in reversed(bill.history):
        if h.chamber is not None:
            return h.chamber
    return bill.origin_chamber


def fmt_num(v: LeverValue) -> str:
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, str):
        return v
    return f"{v:.2f}".rstrip("0").rstrip(".") if v != int(v) else str(int(v))


def lever_range(lever_min: float | None, lever_max: float | None) -> float:
    return float(lever_max or 0.0) - float(lever_min or 0.0)


def numeric(v: LeverValue) -> float | None:
    return None if isinstance(v, (bool, str)) else float(v)


def apply_changes(levers: Mapping[str, LeverValue], changes: list) -> dict[str, LeverValue]:
    out = dict(levers)
    for ch in changes:
        out[ch.lever_id] = ch.to_value
    return out
