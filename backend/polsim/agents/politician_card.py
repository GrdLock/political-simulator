"""One compact persona line for a politician, shared by every package that prompts about legislators."""

from ..config import StaticData
from ..contracts.people import Politician

AXIS_WORD = {
    "market": "markets", "austerity": "austerity", "tradition": "tradition", "authority": "state-authority", "green": "environment",
}
LEGEND = (
    "Ideology scores run -1 to +1: markets + = less intervention; austerity + = lower spending; tradition + = more "
    "traditional social policy; state-authority + = stronger enforcement powers; environment + = higher priority."
)


def card(p: Politician, static: StaticData | None = None) -> str:
    """e.g. 'Dana Reyes (R, Fiscal hawks, representative, 54). District: Fox Valley, 62% urban, median income $58,000. Ideology: markets +0.8, ... Interests: ... Loyalty to leadership 0.85.'"""
    faction = p.faction
    if static is not None and p.faction in static.factions:
        faction = static.factions[p.faction].name
    d = p.district_profile
    ideo = ", ".join(f"{AXIS_WORD.get(k, k)} {v:+.1f}" for k, v in p.ideology_vector.items())
    parts = [
        f"{p.name} ({p.party}, {faction}, {p.role.replace('_', ' ')}, {p.age}).",
        f"District: {d.name}, {d.urban_share * 100:.0f}% urban, median income ${d.median_income:,.0f}, {d.senior_share * 100:.0f}% seniors.",
        f"Ideology: {ideo}.",
    ]
    if p.interests:
        parts.append("Interests: " + ", ".join(p.interests) + ".")
    parts.append(f"Ambition {p.ambition:.1f}, loyalty to leadership {p.loyalty:.2f}, approval {p.approval:.0f}.")
    if p.memory_summary:
        parts.append(p.memory_summary[:240].rstrip())
    return " ".join(parts)
