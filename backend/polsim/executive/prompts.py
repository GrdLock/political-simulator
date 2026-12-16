"""Prompt for executive orders. Same template for every country; party and faction fields vary."""

from ..contracts.interfaces import SimContext
from ..contracts.people import Politician

ORDER_SYSTEM = (
    "You are the head of government choosing one executive order from a short list of small administrative "
    "adjustments. Pick the option that best fits your faction's priorities and the current conditions, and write a "
    'short title and one or two sentences of order text. Reply with JSON only: {"option":number,"title":"...",'
    '"text":"..."}. option is the number of the chosen entry.'
)


def order_prompt(ctx: SimContext, president: Politician, options: list[str], conditions: list[str]) -> str:
    f = ctx.static.factions.get(president.faction)
    rows = "\n".join(f"{i + 1}. {o}" for i, o in enumerate(options))
    return (
        f"President: {president.name}, {f.name if f else president.faction} ({president.party}); priorities "
        f"{', '.join(f.priorities[:4]) if f else 'none'}.\nConditions: {'; '.join(conditions) or 'near baseline'}\n"
        f"Options:\n{rows}"
    )
