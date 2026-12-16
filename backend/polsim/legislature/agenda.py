"""Yearly agenda: the leadership picks priorities from a ranked catalog shortlist; members add their own bills.

Agenda items become `drafted` placeholder bills with a planned drafting month (`introduced_month` until introduced)."""

import math
from dataclasses import dataclass

from pydantic import BaseModel, Field

from ..common.rng import rng_for
from ..contracts.common import Chamber, CountryId
from ..contracts.interfaces import SimContext
from ..contracts.legislation import Bill, StageEvent
from ..contracts.people import Politician
from ..contracts.policy import PolicyCatalogEntry
from ..governance.compile import compile_catalog_changes
from . import prompts
from .alignment import ideology_fit
from .compiler import PLAN_PREFIX, same_value
from .util import chamber_members, fmt_num, month_of_year, settled_levers, year_index

SHORTLIST = 12
NOVELTY_MONTHS = 36
MAX_PRIORITIES = 6
DOMAIN_ISSUES: dict[str, tuple[str, ...]] = {
    "taxes": ("tax",), "spending": ("debt", "infrastructure", "deficit"), "healthcare": ("health",),
    "minimum_wage": ("jobs", "wage", "cost of living"), "labor": ("jobs", "wage"), "business_regulation": ("business",),
    "environment_energy": ("environment", "energy", "climate"), "housing_zoning": ("housing",),
    "education": ("school", "education"), "safety_net": ("retirement", "inequality", "cost of living", "gaps"),
    "criminal_justice": ("crime", "drug"), "guns": ("gun",), "monetary": ("cost of living", "price", "inflation"),
    "civil_liberties": ("liberties", "privacy", "social"), "government_structure": ("government", "accountab"),
}


class Strategy(BaseModel):
    priorities: list[str] = Field(default_factory=list)
    original_idea: str = Field(default="", max_length=200)
    original_levers: list[str] = Field(default_factory=list)


@dataclass
class Ranked:
    entry: PolicyCatalogEntry
    score: float
    support: float
    note: str


def top_issues(ctx: SimContext, c: CountryId) -> list[str]:
    cs = ctx.country(c)
    if cs.polls:
        return [str(i) for i, _ in cs.polls[-1].top_issues][:5]
    tally: dict[str, float] = {}
    for cit in cs.citizens.values():
        for rank, issue in enumerate(cit.issue_priorities[:3]):
            tally[issue] = tally.get(issue, 0.0) + cit.weight * (1.0 - 0.25 * rank)
    return [k for k, _ in sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))][:5]


def condition_goodness(ctx: SimContext, c: CountryId) -> dict[str, float]:
    """Metric -> (value - baseline) / scale, signed so that + is better. Same rule for every country."""
    cs = ctx.country(c)
    base = ctx.static.baseline_metrics
    out: dict[str, float] = {}
    for mid, md in ctx.static.metrics.items():
        if mid in cs.metrics and mid in base:
            d = (cs.metrics[mid] - base[mid]) / md.normalization.scale
            out[mid] = d if md.higher_is_better else -d
    return out


def condition_notes(ctx: SimContext, c: CountryId) -> list[str]:
    cs = ctx.country(c)
    good = condition_goodness(ctx, c)
    base = ctx.static.baseline_metrics
    worst = sorted(good.items(), key=lambda kv: (-abs(kv[1]), kv[0]))[:3]
    return [
        f"{ctx.static.metrics[m].name} {cs.metrics[m]:.1f} vs baseline {base[m]:.1f}" for m, g in worst if abs(g) > 0.15
    ]


def recently_tried(ctx: SimContext, c: CountryId) -> set[str]:
    cs = ctx.country(c)
    return {
        r for b in cs.bills.values() if ctx.month - b.introduced_month <= NOVELTY_MONTHS for r in b.catalog_refs
    }


def pending_levers(ctx: SimContext, c: CountryId) -> set[str]:
    cs = ctx.country(c)
    out: set[str] = set()
    for b in cs.bills.values():
        if b.stage in ("died", "enacted"):
            continue
        for r in b.catalog_refs:
            e = ctx.static.catalog.get(r)
            if e:
                out |= {x.lever_id for x in e.lever_changes}
    return out


def faction_weights(ctx: SimContext, c: CountryId) -> dict[str, float]:
    cs = ctx.country(c)
    n: dict[str, int] = {}
    for p in cs.politicians.values():
        if p.role in ("representative", "senator"):
            n[p.faction] = n.get(p.faction, 0) + 1
    tot = sum(n.values()) or 1
    return {k: v / tot for k, v in n.items()}


def rank_catalog(ctx: SimContext, c: CountryId) -> list[Ranked]:
    """Catalog entries worth considering now, best first. Entries that would change nothing, were tried in the last
    3 years or collide with a pending bill are skipped."""
    static = ctx.static
    settled = settled_levers(ctx, c)
    weights = faction_weights(ctx, c)
    issues = [i.lower() for i in top_issues(ctx, c)]
    good = condition_goodness(ctx, c)
    tried = recently_tried(ctx, c)
    busy = pending_levers(ctx, c)
    rng = rng_for(ctx.world.seed, f"agenda.rank.{c}", ctx.month)
    out: list[Ranked] = []
    for eid in sorted(static.catalog):
        e = static.catalog[eid]
        if eid in tried or not compile_catalog_changes(e, settled, static):
            continue
        if {x.lever_id for x in e.lever_changes} & busy:
            continue
        support = sum(w * e.faction_support.get(f, 0.0) for f, w in weights.items()) if weights else 0.5
        kws = DOMAIN_ISSUES.get(e.domain, ())
        rel = sum(1.0 - 0.15 * r for r, iss in enumerate(issues) if any(k in iss for k in kws))
        need = 0.0
        for fx in e.expected_effects:
            md = static.metrics.get(fx.metric)
            if md is None or fx.metric not in good or fx.direction not in ("up", "down"):
                continue
            improves = (fx.direction == "up") == md.higher_is_better
            if improves and good[fx.metric] < 0:
                need += -good[fx.metric]
        score = 1.0 * support + 0.3 * min(1.0, rel) + 0.25 * math.tanh(need) + float(rng.normal(0.0, 0.03))
        note = "addresses a metric below baseline" if need > 0.2 else "no pressing condition"
        out.append(Ranked(e, score, support, note))
    out.sort(key=lambda r: (-r.score, r.entry.id))
    return out


def pick_sponsor(
    ctx: SimContext, c: CountryId, chamber: Chamber, entry: PolicyCatalogEntry | None, salt: str,
    faction: str | None = None,
) -> Politician:
    members = chamber_members(ctx.country(c), chamber) or chamber_members(ctx.country(c), "house")
    members = [m for m in members if faction is None or m.faction == faction] or members
    rng = rng_for(ctx.world.seed, f"agenda.sponsor.{c}.{salt}", ctx.month)
    if entry is None:
        return members[int(rng.integers(0, len(members)))]
    ranked = sorted(members, key=lambda p: (-(entry.faction_support.get(p.faction, 0.0) + 0.02 * p.terms_served), p.id))
    return ranked[int(rng.integers(0, min(3, len(ranked))))]


def _new_placeholder(
    ctx: SimContext, c: CountryId, *, title: str, summary: str, sponsor: Politician, chamber: Chamber,
    refs: list[str], tags: list[str], planned: int, year: int, levers: list[str] | None = None, budget: bool = False,
) -> Bill:
    cs = ctx.country(c)
    note = f"agenda {year}" + (f" levers={','.join(levers)}" if levers else "")
    bill = Bill(
        id=ctx.new_id(c, "bill", cs.bills), country=c, title=title, sponsor_id=sponsor.id, origin_chamber=chamber,
        text="", summary=summary, catalog_refs=refs, constitutional_tags=tags, is_budget=budget, stage="drafted",
        history=[StageEvent(stage="drafted", month=ctx.month, chamber=chamber, note=note)], introduced_month=planned,
    )
    cs.bills[bill.id] = bill
    ctx.emit("bill.updated", {"bill": bill}, c)
    return bill


def plan_levers(bill: Bill) -> list[str]:
    for h in bill.history:
        if h.stage == "drafted" and " levers=" in h.note:
            return h.note.split(" levers=", 1)[1].split()[0].split(",")
    return []


def _planned_months(ctx: SimContext, c: CountryId, n: int) -> list[int]:
    moy = month_of_year(ctx.month)
    horizon = 7 if year_index(ctx.month) == 0 else 9
    span = max(1, min(horizon, 12 - moy))
    rng = rng_for(ctx.world.seed, f"agenda.months.{c}", ctx.month)
    return sorted(ctx.month + int(rng.integers(0, span)) for _ in range(n))


def _origin(ctx: SimContext, c: CountryId, domain: str | None, salt: str) -> Chamber:
    if domain == "taxes":
        return "house"
    rng = rng_for(ctx.world.seed, f"agenda.origin.{c}.{salt}", ctx.month)
    return "senate" if float(rng.random()) < 0.25 else "house"


def _fallback_strategy(ctx: SimContext, c: CountryId, ranked: list[Ranked]) -> Strategy:
    rng = rng_for(ctx.world.seed, f"agenda.fallback.{c}", ctx.month)
    pri = [r.entry.id for r in ranked[:MAX_PRIORITIES]]
    idea, levers = "", []
    if float(rng.random()) < 0.35:
        pool = sorted((lv for lv in ctx.static.levers.values() if lv.type == "continuous" and "GDP" not in lv.unit), key=lambda lv: lv.id)
        lv = pool[int(rng.integers(0, len(pool)))]
        idea, levers = f"Adjust {lv.name}", [lv.id]
    return Strategy(priorities=pri, original_idea=idea, original_levers=levers)


async def run_strategy(ctx: SimContext, c: CountryId) -> list[Bill]:
    """Create this year's agenda once per sim-year. Returns the placeholder bills."""
    cs = ctx.country(c)
    year = year_index(ctx.month)
    mark = f"agenda {year}"
    if any(h.stage == "drafted" and h.note.startswith(mark) for b in cs.bills.values() for h in b.history[:1]):
        return []
    cfg = ctx.static.sim.get("legislature", {})
    cap = int(cfg.get("drafts_per_year", 14))
    ranked = rank_catalog(ctx, c)
    leader_id = cs.institutions.leadership.get("speaker")
    leader = cs.politicians.get(leader_id) if leader_id else None
    short = ranked[:SHORTLIST]
    shortlist_ids = {r.entry.id for r in short}

    def fallback() -> Strategy:
        return _fallback_strategy(ctx, c, ranked)

    def validate(out: Strategy) -> list[str]:
        errs = [f"{i} is not in the candidate list" for i in out.priorities if i not in shortlist_ids]
        errs += [f"{i} is not a lever id" for i in out.original_levers if i not in ctx.static.levers]
        if not out.priorities and not out.original_idea:
            errs.append("choose at least one priority")
        return errs

    strat = fallback()
    if short:
        strat = await ctx.llm.complete(
            "leader_strategy", country=c, month=ctx.month, system=prompts.STRATEGY_SYSTEM,
            prompt=prompts.strategy_prompt(
                ctx, leader,
                [(r.entry.id, r.entry.name, r.entry.domain, r.support, r.note) for r in short],
                top_issues(ctx, c), condition_notes(ctx, c),
            ),
            schema=Strategy, fallback=fallback, validate=validate,
        )
    chosen: list[str] = []
    for i in strat.priorities:
        if i in shortlist_ids and i not in chosen:
            chosen.append(i)
    chosen = chosen[:MAX_PRIORITIES]
    original: list[str] = (
        [lv for lv in strat.original_levers if lv in ctx.static.levers] if strat.original_idea.strip() else []
    )
    n_member = cap - len(chosen) - (1 if original else 0)

    rng = rng_for(ctx.world.seed, f"agenda.members.{c}", ctx.month)
    pool = [r for r in ranked if r.entry.id not in chosen]
    used_levers = {x.lever_id for i in chosen for x in ctx.static.catalog[i].lever_changes}
    member_ids: list[str] = []
    sponsor_faction: dict[str, str] = {}
    fw = faction_weights(ctx, c)
    fkeys = sorted(fw)
    while pool and len(member_ids) < n_member:
        # a member from a random faction (by seat share) brings forward a bill their faction likes
        fac = fkeys[int(rng.choice(len(fkeys), p=[fw[k] for k in fkeys]))] if fkeys else ""
        w = [math.exp(3.0 * (r.score - r.support + r.entry.faction_support.get(fac, 0.5))) for r in pool]
        pick = float(rng.random()) * sum(w)
        acc, idx = 0.0, len(pool) - 1
        for i, x in enumerate(w):
            acc += x
            if pick < acc:
                idx = i
                break
        r = pool.pop(idx)
        lv = {x.lever_id for x in r.entry.lever_changes}
        if lv & used_levers:
            continue
        used_levers |= lv
        member_ids.append(r.entry.id)
        sponsor_faction[r.entry.id] = fac

    items: list[tuple[str, str | None]] = [("catalog", i) for i in chosen + member_ids]
    if original:
        items.append(("original", None))
    repeal = _repeal_candidate(ctx, c, rng)
    if repeal is not None and len(items) < cap:
        items.append(("repeal", repeal))
    months = _planned_months(ctx, c, len(items))
    out: list[Bill] = []
    for (kind, ref), planned in zip(items, months, strict=True):
        if kind == "catalog" and ref:
            e = ctx.static.catalog[ref]
            ch = _origin(ctx, c, e.domain, ref)
            sp = pick_sponsor(ctx, c, ch, e, ref, sponsor_faction.get(ref))
            out.append(_new_placeholder(
                ctx, c, title=e.name, summary=e.description, sponsor=sp, chamber=ch, refs=[e.id],
                tags=list(e.constitutional_tags), planned=planned, year=year,
            ))
        elif kind == "original":
            ch = _origin(ctx, c, None, "original")
            sp = leader if leader and leader.role in ("representative", "senator") else pick_sponsor(ctx, c, ch, None, "orig")
            if sp.role == "senator":
                ch = "senate"
            elif sp.role == "representative":
                ch = "house"
            out.append(_new_placeholder(
                ctx, c, title=strat.original_idea.strip()[:120] or "Original bill", summary=strat.original_idea.strip(),
                sponsor=sp, chamber=ch, refs=[], tags=[], planned=planned, year=year, levers=list(original),
            ))
        elif kind == "repeal" and ref:
            law = cs.laws[ref]
            refs = [f"{PLAN_PREFIX}{x.lever_id}={fmt_num(x.from_value)}" for x in law.lever_changes if x.struck_month is None]
            ch = _origin(ctx, c, None, "repeal")
            sp = pick_sponsor(ctx, c, ch, None, "repeal")
            out.append(_new_placeholder(
                ctx, c, title=f"Repeal of {law.title}", summary=f"Repeals {law.title} and restores prior settings.",
                sponsor=sp, chamber=ch, refs=refs, tags=list(law.constitutional_tags), planned=planned, year=year,
                levers=[x.lever_id for x in law.lever_changes],
            ))
    return out


def _repeal_candidate(ctx: SimContext, c: CountryId, rng) -> str | None:  # noqa: ANN001
    """Occasionally a faction wants to undo a law in force: the one with the worst fit for the leadership's faction."""
    if float(rng.random()) > 0.2:
        return None
    cs = ctx.country(c)
    lid = cs.institutions.leadership.get("speaker")
    leader = cs.politicians.get(lid) if lid else None
    if leader is None:
        return None
    settled = settled_levers(ctx, c)
    pending = {b.title for b in cs.bills.values() if b.stage not in ("died", "enacted")}
    best: tuple[float, str] | None = None
    for law in sorted(cs.laws.values(), key=lambda x: x.id):
        if law.status != "active" or law.source != "bill" or f"Repeal of {law.title}" in pending:
            continue
        changes = [x for x in law.lever_changes if x.struck_month is None]
        if not changes or any(not same_value(settled[x.lever_id], x.to_value) for x in changes if x.lever_id in settled):
            continue
        fit = ideology_fit(leader.ideology_vector, changes, ctx.static)
        if fit < -0.3 and (best is None or fit < best[0]):
            best = (fit, law.id)
    return best[1] if best else None
