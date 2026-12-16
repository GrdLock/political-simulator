"""Vote on a bill with the standard pre-score and context text. Shared by the pipeline, overrides and the budget."""

from ..clock.activity import activity
from ..contracts.common import Chamber, CountryId
from ..contracts.interfaces import SimContext
from ..contracts.legislation import Bill, Vote
from .alignment import make_bill_prescore, party_leader_for
from .votes import hold_vote


def bill_context(bill: Bill) -> str:
    impact = bill.compiled.budget_impact_estimate if bill.compiled else 0.0
    return f"{bill.title}: {bill.summary} Estimated deficit effect {impact:+.2f}% of GDP per year."


async def bill_vote(
    ctx: SimContext, c: CountryId, bill: Bill, *, chamber: Chamber, stage: str, subject: str, threshold: float,
    members: list[str] | None = None, label: str | None = None, dirty: set[str] | None = None,
) -> Vote:
    ps = make_bill_prescore(ctx, c, bill, label=label or f"{stage}.{chamber}.{len(bill.vote_ids)}", leader_id=party_leader_for(ctx, c, chamber))
    async with activity(f"Country {c}: {stage} vote on {bill.title}"):
        vote = await hold_vote(
            ctx, c, chamber=chamber, stage=stage, subject=subject, prescore=ps, threshold=threshold,  # type: ignore[arg-type]
            context=bill_context(bill), bill=bill, members=members, emit_politicians=dirty is None,
        )
    if dirty is not None:
        dirty.update(vote.member_votes)
    return vote
