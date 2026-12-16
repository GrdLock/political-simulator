"""Scripted governance: no LLM, no politicians. Every 2-3 months a catalog bill is drawn with probability
proportional to the country's party support squared and enacted straight away. Used for headless runs and tests.

Stateless: the action months and the draws come from `rng_for(seed, stream, month)`, so a run restored from a snapshot
continues exactly as an uninterrupted one would."""

from ..common.rng import rng_for
from ..contracts.interfaces import SimContext
from ..contracts.legislation import Bill, CompiledBill, Law, StageEvent
from ..contracts.policy import PolicyCatalogEntry
from .compile import compile_catalog_changes

SPONSOR = "scripted"
MAX_DRAWS = 6


def action_months(seed: int, country: str, horizon: int = 600) -> set[int]:
    """Months in which a bill is attempted: gaps of 2 or 3 months, starting from month 2 or 3."""
    rng = rng_for(seed, f"scripted.gaps.{country}", 0)
    out: set[int] = set()
    m = 0
    while m < horizon:
        m += int(rng.integers(2, 4))
        out.add(m)
    return out


class ScriptedGovernance:
    async def setup(self, ctx: SimContext, country: str) -> None:  # noqa: ARG002
        return None

    async def run_month(self, ctx: SimContext, country: str) -> None:
        if ctx.month not in action_months(ctx.world.seed, country):
            return
        catalog = sorted(ctx.static.catalog.values(), key=lambda e: e.id)
        if not catalog:
            return
        cs = ctx.country(country)  # type: ignore[arg-type]
        rng = ctx.rng(f"scripted.pick.{country}")
        weights = [getattr(e.party_support, country) ** 2 for e in catalog]
        pool = list(zip(catalog, weights, strict=True))
        for _ in range(min(MAX_DRAWS, len(pool))):
            total = sum(w for _, w in pool)
            if total <= 0:
                return
            r = float(rng.random()) * total
            acc, idx = 0.0, len(pool) - 1
            for i, (_, w) in enumerate(pool):
                acc += w
                if r < acc:
                    idx = i
                    break
            entry = pool.pop(idx)[0]
            changes = compile_catalog_changes(entry, cs.levers, ctx.static)
            if changes:
                self._enact(ctx, country, entry, changes)
                return

    def _enact(self, ctx: SimContext, country: str, entry: PolicyCatalogEntry, changes: list) -> None:
        cs = ctx.country(country)  # type: ignore[arg-type]
        m = ctx.month
        bill_id = ctx.new_id(cs.id, "bill", cs.bills)
        law_id = ctx.new_id(cs.id, "law", cs.laws)
        stages = ["introduced", "committee_vote", "floor_vote", "presented", "signed", "enacted"]
        bill = Bill(
            id=bill_id, country=cs.id, title=entry.name, sponsor_id=SPONSOR, text=entry.description,
            summary=entry.description, catalog_refs=[entry.id], constitutional_tags=list(entry.constitutional_tags),
            stage="enacted", introduced_month=m,
            history=[StageEvent(stage=s, month=m) for s in stages],  # type: ignore[arg-type]
            compiled=CompiledBill(bill_id=bill_id, lever_changes=changes, budget_impact_estimate=0.0),
        )
        lag = int(ctx.static.sim.get("legislature", {}).get("implementation_lag_months", 3))
        law = Law(
            id=law_id, country=cs.id, bill_id=bill_id, title=entry.name, summary=entry.description,
            text=entry.description, enacted_month=m, effective_month=m + lag, lever_changes=changes,
            constitutional_tags=list(entry.constitutional_tags),
        )
        cs.bills[bill_id] = bill
        cs.laws[law_id] = law
        ctx.emit("bill.updated", {"bill": bill}, cs.id)
        ctx.emit("law.updated", {"law": law, "change": "enacted"}, cs.id)
        ctx.emit("headline", {"text": f"{entry.name} becomes law", "kind": "law", "ref_id": law_id}, cs.id)
