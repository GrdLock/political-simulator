"""Bill Compiler: final bill text -> {lever_id, to_value, phase_in_years}, validated, with a deterministic fallback.

Bills that follow a catalog entry (or carry a `plan:` ref, as budget and repeal bills do) have *expected* lever targets.
Compiled numbers must match them within tolerance, so a misread number cannot reach the engine."""

import logging
import re
from collections import defaultdict
from typing import TYPE_CHECKING

from pydantic import BaseModel

from ..contracts.common import CountryId, LeverValue
from ..contracts.interfaces import SimContext
from ..contracts.legislation import Bill, CompiledBill, LeverChange
from ..contracts.policy import PolicyCatalogEntry, PolicyLever
from ..governance.compile import compile_catalog_changes
from . import prompts
from .util import DOMAIN_COMMITTEE, apply_changes, fmt_num, settled_levers

if TYPE_CHECKING:
    from ..config import StaticData

log = logging.getLogger("polsim.legislature.compiler")

PLAN_PREFIX = "plan:"
MAX_RELEVANT = 14
AMEND_RE = re.compile(r"\[lever_id=([a-z0-9_]+) to_value=([^\]\s]+)\]")
TEXT_CHANGE_RE = re.compile(r"\(([a-z][a-z0-9_]*)\)\s+to\s+(-?\d+(?:\.\d+)?|on|off|true|false|[a-z_]+)")
PHASE_RE = re.compile(r"over\s+(\d+(?:\.\d+)?)\s+year")

STATS: dict[str, dict[str, int]] = defaultdict(
    lambda: {"compiles": 0, "valid_first_pass": 0, "valid_final": 0, "fallback_used": 0, "invalid": 0}
)
"""Per country counters. Process-wide; `compile_validity(country)` gives the share of compiles that were valid."""


def compile_validity(country: str | None = None) -> float:
    rows = [STATS[country]] if country else list(STATS.values())
    n = sum(r["compiles"] for r in rows)
    return sum(r["valid_final"] for r in rows) / n if n else 1.0


class ChangeOut(BaseModel):
    lever_id: str
    to_value: float | str | bool
    phase_in_years: float = 1.0
    """Outside 0-10 years (a calendar year, say) it is replaced by the planned phase-in, or 1 year without a plan."""


class CompileOut(BaseModel):
    changes: list[ChangeOut]


# ------------------------------------------------------------- expectations
def catalog_entries(ctx: SimContext, bill: Bill) -> list[PolicyCatalogEntry]:
    return [ctx.static.catalog[r] for r in bill.catalog_refs if r in ctx.static.catalog]


def parse_value(raw: str, lever: PolicyLever) -> LeverValue | None:
    low = raw.strip().lower()
    if lever.type == "boolean":
        return True if low in ("true", "on", "yes") else False if low in ("false", "off", "no") else None
    if lever.type == "categorical":
        return raw.strip()
    try:
        return float(raw)
    except ValueError:
        return None


def _targets(bill: Bill, static: "StaticData") -> dict[str, LeverValue]:
    out: dict[str, LeverValue] = {}
    for ref in bill.catalog_refs:
        if ref.startswith(PLAN_PREFIX) and "=" in ref:
            lid, raw = ref[len(PLAN_PREFIX):].split("=", 1)
            lever = static.levers.get(lid)
            v = parse_value(raw, lever) if lever else None
            if v is not None:
                out[lid] = v
    return out


def amendment_targets(bill: Bill, static: "StaticData") -> dict[str, LeverValue]:
    out: dict[str, LeverValue] = {}
    for a in bill.amendments:
        if not a.adopted:
            continue
        m = AMEND_RE.search(a.text)
        lever = static.levers.get(m.group(1)) if m else None
        if m and lever:
            v = parse_value(m.group(2), lever)
            if v is not None:
                out[m.group(1)] = v
    return out


def expected_changes(ctx: SimContext, c: CountryId, bill: Bill) -> list[LeverChange] | None:
    """Lever changes the text is supposed to make (catalog + plan, with adopted amendments), or None for original bills."""
    static = ctx.static
    entries = catalog_entries(ctx, bill)
    plan = _targets(bill, static)
    if not entries and not plan:
        return None
    working = dict(settled_levers(ctx, c))
    out: dict[str, LeverChange] = {}
    for e in entries:
        for ch in compile_catalog_changes(e, working, static):
            prev = out.get(ch.lever_id)
            out[ch.lever_id] = ch if prev is None else ch.model_copy(update={"from_value": prev.from_value})
            working[ch.lever_id] = ch.to_value
    for lid, v in plan.items():
        lever = static.levers[lid]
        cur = working.get(lid, lever.baseline_value)
        if lever.validate_value(v) is None and cur != v:
            out[lid] = LeverChange(lever_id=lid, from_value=cur, to_value=v, phase_in_years=1.0)
            working[lid] = v
    for lid, v in amendment_targets(bill, static).items():
        if lid in out:
            out[lid] = out[lid].model_copy(update={"to_value": v})
    return list(out.values())


def budget_hint(ctx: SimContext, c: CountryId, bill: Bill) -> float:
    """Deficit effect before the bill is compiled: catalog expectation, or the estimate of the expected changes."""
    exp = expected_changes(ctx, c, bill)
    if exp:
        return estimate_impact(ctx, c, exp)
    for e in catalog_entries(ctx, bill):
        for fx in e.expected_effects:
            if fx.metric == "deficit":
                mid = sum(fx.magnitude_range) / 2
                return mid if fx.direction == "up" else -mid if fx.direction == "down" else 0.0
    return 0.0


def estimate_impact(ctx: SimContext, c: CountryId, changes: list[LeverChange]) -> float:
    """Annual deficit change at full phase-in, % of GDP. Uses engine.budget when available."""
    cs = ctx.country(c)
    before = settled_levers(ctx, c)
    after = apply_changes(before, changes)
    try:
        from ..engine.budget import estimate_budget_impact

        return float(estimate_budget_impact(ctx.static, before, after, cs.metrics))
    except ImportError:
        pass
    except Exception as exc:  # engine problems must not stop legislation
        log.warning("budget estimate failed, using local approximation: %s", exc)
    total = 0.0
    for ch in changes:
        lever = ctx.static.levers.get(ch.lever_id)
        a, b = _num(ch.from_value), _num(ch.to_value)
        if lever is None or a is None or b is None:
            continue
        if "GDP" in lever.unit:
            total += b - a
        elif lever.domain == "taxes" and lever.unit.startswith("%"):
            total -= 0.12 * (b - a)
    return total


def same_value(a: LeverValue, b: LeverValue) -> bool:
    x, y = _num(a), _num(b)
    return a == b if x is None or y is None else abs(x - y) < 1e-9


def _num(v: LeverValue) -> float | None:
    return None if isinstance(v, (bool, str)) else float(v)


# ------------------------------------------------------------- relevant levers
def relevant_levers(ctx: SimContext, c: CountryId, bill: Bill) -> list[PolicyLever]:
    static = ctx.static
    ids: list[str] = []
    exp = expected_changes(ctx, c, bill) or []
    ids += [ch.lever_id for ch in exp]
    for e in catalog_entries(ctx, bill):
        ids += [x.lever_id for x in e.lever_changes]
    text = f"{bill.title} {bill.summary} {bill.text}".lower()
    scored: list[tuple[int, str]] = []
    committee = bill.committee.split("_", 1)[1] if "_" in bill.committee else ""
    domains = {d for d, k in DOMAIN_COMMITTEE.items() if k == committee} | {e.domain for e in catalog_entries(ctx, bill)}
    for lid, lever in static.levers.items():
        if lid in ids:
            continue
        score = 0
        if lid in text:
            score += 6
        toks = [t for t in re.split(r"[^a-z]+", lever.name.lower()) if len(t) >= 5]
        score += sum(2 for t in toks if t in text)
        if lever.domain in domains:
            score += 1
        if score:
            scored.append((-score, lid))
    ids += [lid for _, lid in sorted(scored)]
    seen: dict[str, None] = {}
    for lid in ids:
        if lid in static.levers:
            seen.setdefault(lid)
    return [static.levers[lid] for lid in list(seen)[:MAX_RELEVANT]]


# ------------------------------------------------------------- build + validate
def build_changes(
    out: CompileOut, settled: dict[str, LeverValue], static: "StaticData", expected: list[LeverChange] | None = None
) -> tuple[list[LeverChange], list[str]]:
    changes: list[LeverChange] = []
    errs: list[str] = []
    planned = {x.lever_id: x.phase_in_years for x in expected or []}
    for ch in out.changes:
        lever = static.levers.get(ch.lever_id)
        if lever is None:
            errs.append(f"unknown lever id {ch.lever_id!r}")
            continue
        raw = ch.to_value
        v: LeverValue | None
        if lever.type == "continuous":
            v = parse_value(raw, lever) if isinstance(raw, str) else None if isinstance(raw, bool) else float(raw)
        elif lever.type == "boolean":
            v = raw if isinstance(raw, bool) else parse_value(raw, lever) if isinstance(raw, str) else (
                bool(raw) if raw in (0.0, 1.0) else None
            )
        else:
            v = None if isinstance(raw, bool) else str(raw)
        if v is None:
            errs.append(f"{ch.lever_id}: cannot read value {ch.to_value!r}")
            continue
        changes.append(
            LeverChange(
                lever_id=ch.lever_id, from_value=settled.get(ch.lever_id, lever.baseline_value), to_value=v,
                phase_in_years=ch.phase_in_years if 0 <= ch.phase_in_years <= 10 else planned.get(ch.lever_id, 1.0),
            )
        )
    return changes, errs


def drop_idle(changes: list[LeverChange], expected: list[LeverChange] | None) -> list[LeverChange]:
    """Remove entries that cannot change policy: exact repeats, and levers listed at the value already in force. A lever
    the bill is meant to change is never dropped when that is its only entry, so a misread number is still rejected."""
    want = {x.lever_id for x in expected or []}
    moving = {x.lever_id for x in changes if not same_value(x.from_value, x.to_value)}
    out: list[LeverChange] = []
    for ch in changes:
        if any(o.lever_id == ch.lever_id and same_value(o.to_value, ch.to_value) for o in out):
            continue
        if ch.lever_id not in moving and (ch.lever_id in want or expected is None):
            out.append(ch)
        elif not same_value(ch.from_value, ch.to_value):
            out.append(ch)
    return out


def validate_changes(
    changes: list[LeverChange], expected: list[LeverChange] | None, static: "StaticData"
) -> list[str]:
    errs: list[str] = []
    if not changes:
        errs.append("no lever changes found in the bill")
    seen: set[str] = set()
    for ch in changes:
        lever = static.levers.get(ch.lever_id)
        if lever is None:
            errs.append(f"unknown lever id {ch.lever_id!r}")
            continue
        if ch.lever_id in seen:
            errs.append(f"{ch.lever_id} appears twice")
        seen.add(ch.lever_id)
        e = lever.validate_value(ch.to_value)
        if e:
            errs.append(e)
            continue
        if same_value(ch.from_value, ch.to_value):
            errs.append(f"{ch.lever_id}: value {fmt_num(ch.to_value)} is already in force, no real change")
    if expected is not None:
        want = {x.lever_id: x for x in expected}
        have = {x.lever_id: x for x in changes}
        for lid in want:
            if lid not in have:
                errs.append(f"missing change for {lid}: the bill sets it to {fmt_num(want[lid].to_value)}")
        for lid in have:
            if lid not in want:
                errs.append(f"{lid} is not part of this bill")
        for lid, w in want.items():
            h = have.get(lid)
            if h is None:
                continue
            lever = static.levers[lid]
            a, b = _num(w.to_value), _num(h.to_value)
            if a is None or b is None:
                if w.to_value != h.to_value:
                    errs.append(f"{lid}: the bill says {fmt_num(w.to_value)}, you wrote {fmt_num(h.to_value)}")
            else:
                span = float((lever.max or 0.0) - (lever.min or 0.0))
                tol = max(0.03 * abs(a), 0.01 * span, 1e-6)
                if abs(a - b) > tol:
                    errs.append(f"{lid}: the bill says {fmt_num(a)} {lever.unit}, you wrote {fmt_num(b)}")
    return errs


def _fallback_out(ctx: SimContext, c: CountryId, bill: Bill) -> CompileOut:
    exp = expected_changes(ctx, c, bill)
    if exp is not None:
        return CompileOut(changes=[
            ChangeOut(lever_id=x.lever_id, to_value=x.to_value, phase_in_years=x.phase_in_years) for x in exp
        ])
    out: dict[str, ChangeOut] = {}
    for m in TEXT_CHANGE_RE.finditer(bill.text):
        lever = ctx.static.levers.get(m.group(1))
        if lever is None:
            continue
        v = parse_value(m.group(2), lever)
        if v is None:
            continue
        ph = PHASE_RE.search(bill.text[m.end(): m.end() + 80])
        out[lever.id] = ChangeOut(lever_id=lever.id, to_value=v, phase_in_years=float(ph.group(1)) if ph else 1.0)
    return CompileOut(changes=list(out.values()))


async def compile_bill(ctx: SimContext, c: CountryId, bill: Bill) -> CompiledBill:
    """Compile and validate; sets `bill.compiled` and returns it. Invalid originals carry `validation_errors`."""
    static = ctx.static
    settled = settled_levers(ctx, c)
    expected = expected_changes(ctx, c, bill)
    levers = relevant_levers(ctx, c, bill)
    stats = STATS[c]
    stats["compiles"] += 1
    first: list[bool] = []

    def check(out: CompileOut) -> tuple[list[LeverChange], list[str]]:
        ch, errs = build_changes(out, settled, static, expected)
        ch = drop_idle(ch, expected)
        return ch, errs + validate_changes(ch, expected, static)

    def validate(out: CompileOut) -> list[str]:
        errs = check(out)[1]
        if not first:
            first.append(not errs)
        return errs

    result = await ctx.llm.complete(
        "bill_compiler", country=c, month=ctx.month, system=prompts.COMPILE_SYSTEM,
        prompt=prompts.compile_prompt(bill, levers, settled, expected), schema=CompileOut,
        fallback=lambda: _fallback_out(ctx, c, bill), validate=validate,
    )
    changes, errs = check(result)
    if not first:
        first.append(not errs)
    if first[0]:
        stats["valid_first_pass"] += 1
    if errs and expected is not None:
        changes, errs = check(_fallback_out(ctx, c, bill))
        stats["fallback_used"] += 1
    if errs:
        stats["invalid"] += 1
        compiled = CompiledBill(bill_id=bill.id, lever_changes=[], budget_impact_estimate=0.0, validation_errors=errs)
    else:
        stats["valid_final"] += 1
        compiled = CompiledBill(
            bill_id=bill.id, lever_changes=changes, budget_impact_estimate=estimate_impact(ctx, c, changes)
        )
    log.info(
        "compile %s %s: valid=%s first_pass=%s validity=%.2f", c, bill.id, not errs, first[0], compile_validity(c)
    )
    bill.compiled = compiled
    return compiled
