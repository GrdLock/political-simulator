"""Prompt templates for citizens. One template per task, shared by all countries: only the party name, the persona
fields and the factual briefing change. Wording stays descriptive; no ideology is praised or disparaged."""

from functools import lru_cache
from typing import Any

from ..config import DATA, StaticData, read_yaml
from ..contracts.legislation import Bill
from ..contracts.people import Citizen
from ..contracts.world import CountryState

LEAN_TEXT = {
    "R": "leans Republican", "D": "leans Democratic", "L": "leans Libertarian", "I": "independent, no party loyalty",
}
BRIEF_METRICS = (
    "unemployment", "inflation", "gdp_growth", "median_income", "coverage_rate", "violent_crime", "poverty_rate",
    "debt_to_gdp",
)
SCALE_NOTE = "Approval 0 = strongly disapprove, 50 = mixed, 100 = strongly approve."


@lru_cache(maxsize=1)
def _issue_table() -> tuple[list[str], dict[str, str]]:
    items = read_yaml(DATA / "personas" / "issues.yaml")["issues"]
    return [i["id"] for i in items], {i["id"]: i["label"] for i in items}


def issue_ids() -> list[str]:
    return list(_issue_table()[0])


def issue_label(issue_id: str) -> str:
    return _issue_table()[1].get(issue_id, issue_id)


def issue_id_for_label(label: str) -> str | None:
    return next((k for k, v in _issue_table()[1].items() if v == label), None)


CHATTER_SYSTEM = """You write short, realistic social posts for imaginary residents of a country. The country has a President, a two-chamber Congress, a Supreme Court and elections run as in the United States. The governing party is the {party_name}.

Rules:
- Write each post in the first person, in that person's own voice. Their job, money, health, family and recent events shape what they say as much as their party does.
- People differ: some are upbeat, some frustrated, some indifferent, some talk about local or personal matters. About a third of the posts mention the government, Congress or the President directly, in line with that person's party relation, views and circumstances; supporters and opponents of the governing party both speak the way real people do. Avoid caricatures. Do not praise or disparage any party or ideology yourself.
- Only use facts from the briefing or the person's own description. Do not invent laws, numbers or names.
- One or two sentences, at most 40 words. No hashtags, no emojis, no quotation marks around the post. Vary how posts begin.
- sentiment: how the person feels the country is going, from -1 (very negative) to 1 (very positive).
- topic: the id of the issue the post is actually about, chosen from: {issues}.
Reply with JSON only."""

POLL_SYSTEM = """You answer a short opinion poll on behalf of each listed imaginary resident of a country, exactly as that person would. The country has a President, a two-chamber Congress, a Supreme Court and elections run as in the United States. The governing party is the {party_name}.

Rules:
- Base each answer on the person's own circumstances, priorities, party leaning, views and recent events. In real polls people usually rate a government run by their own party 15 to 30 points higher than one run by another party, and independents land in between; hardship such as job loss pulls any person's rating down and good news pushes it up.
- approval: how much the person approves of how the government is handling the country, 0-100. {scale} Start from the person's anchor rating (what someone with their party relation, local conditions and recent events typically says) and move it up or down by at most 15 for anything specific in their description.
- issue: the single issue the person most wants government to focus on now, chosen from: {issues}.
- bill_1, bill_2, bill_3: stance on the pending bill with that number, from -2 (strongly oppose) to 2 (strongly support), 0 = no opinion. Judge each bill against the person's views and finances; people who share a party can still disagree. Use 0 for numbers with no bill.
- Answers must differ between people when their situations differ.
Reply with JSON only."""

VOTE_SYSTEM = """You decide how each listed imaginary resident of a country votes in one election contest, exactly as that person would. The country has a President, a two-chamber Congress, a Supreme Court and elections run as in the United States. The governing party is the {party_name}.

Rules:
- Each person weighs their own circumstances, priorities, party leaning, recent events and how the country is doing. Party loyalty is common but not absolute; some people split their ticket or punish the governing side.
- Choose exactly one letter per person from the options given. Do not favour the first option.
Reply with JSON only."""


_VIEWS = {
    "market": ("favors less government intervention in markets", "favors more government intervention in markets"),
    "austerity": ("favors lower government spending", "favors higher government spending"),
    "tradition": ("prefers traditional social policy", "prefers more progressive social policy"),
    "authority": ("favors stronger law-enforcement powers", "favors stronger individual liberty against the state"),
    "green": ("puts environmental protection ahead of energy and industry", "puts energy and industry ahead of environmental protection"),
}


def views_text(c: Citizen, threshold: float = 0.3) -> str:
    """Plain words for the persona's strongest policy leanings; each axis has two equally neutral poles."""
    items = sorted(((abs(v), k, v) for k, v in c.ideology_vector.items() if k in _VIEWS and abs(v) >= threshold), reverse=True)
    return "; ".join(_VIEWS[k][0 if v > 0 else 1] for _, k, v in items[:3])


def relation(c: Citizen, governing: str) -> str:
    if c.party_id == "I":
        return "independent"
    return "same party as the governing party" if c.party_id == governing else "different party from the governing party"


def persona_line(c: Citizen, tag: str, events: int = 3, include_approval: bool = True, governing: str | None = None,
                 anchor: float | None = None) -> str:
    d = c.demographics
    sex = str(d.get("sex", ""))
    parts = [
        f"{tag}: {c.name}, {d.get('age', '?')}{(', ' + sex) if sex else ''}, {d.get('occupation', 'resident')}",
        f"lives in a {d.get('urbanicity', '')} area, {d.get('region', '')} region, household of {d.get('household_size', '?')}, "
        f"income ${float(d.get('income', 0)):,.0f}",
        f"party: {LEAN_TEXT[c.party_id]}" + (f" ({relation(c, governing)})" if governing else ""),
        "cares most about " + ", ".join(c.issue_priorities),
    ]
    views = views_text(c)
    if views:
        parts.append("views: " + views)
    if c.personality:
        parts.append(c.personality.rstrip("."))
    recent = [e.text.rstrip(".") for e in c.life_feed[-events:]]
    if recent:
        parts.append("recently: " + "; ".join(recent))
    if include_approval:
        parts.append(f"last approval rating given: {c.approval:.0f}")
    if anchor is not None:
        parts.append(f"anchor rating: {round(anchor / 5) * 5}")
    return ". ".join(parts) + "."


def _fmt(static: StaticData, metric_id: str, value: float) -> str:
    m = static.metrics[metric_id]
    unit = m.unit.strip()
    num = f"{value:,.{1 if m.decimals is None else int(m.decimals)}f}"
    if unit == "$":
        return f"${num}"
    return num + ("%" if unit == "%" else "" if unit in ("", "index") else f" {unit}")


def metrics_line(static: StaticData, metrics: dict[str, float]) -> str:
    base = static.baseline_metrics
    out = []
    for k in BRIEF_METRICS:
        if k in metrics and k in static.metrics:
            out.append(f"{static.metrics[k].name} {_fmt(static, k, metrics[k])} (at start {_fmt(static, k, base.get(k, metrics[k]))})")
    return "; ".join(out)


def laws_lines(cs: CountryState, limit: int = 5) -> list[str]:
    laws = sorted((x for x in cs.laws.values() if x.status in ("active", "partially_struck")), key=lambda x: x.enacted_month, reverse=True)
    return [f"- {x.title}: {(x.summary or x.text)[:110].strip()}" for x in laws[:limit]]


_STAGE_RANK = [
    "drafted", "introduced", "referred", "committee_markup", "committee_vote", "scheduled", "floor_debate", "floor_vote",
    "other_chamber", "conference", "presented", "override_vote",
]


def pending_bills(cs: CountryState, limit: int = 3) -> list[Bill]:
    live = [b for b in cs.bills.values() if b.stage in _STAGE_RANK]
    live.sort(key=lambda b: (-_STAGE_RANK.index(b.stage), -b.introduced_month, b.id))
    return live[:limit]


def briefing(static: StaticData, cs: CountryState, month_label: str, bills: list[Bill] | None = None) -> str:
    lines = [f"Date: {month_label}.", "Conditions now: " + metrics_line(static, cs.metrics) + "."]
    laws = laws_lines(cs)
    lines.append("Recent laws in force:" if laws else "No major new laws in force yet.")
    lines += laws
    if bills:
        lines.append("Bills before Congress:")
        lines += [f"- bill_{i + 1}: {b.title} (stage: {b.stage.replace('_', ' ')})" for i, b in enumerate(bills)]
    return "\n".join(lines)


def system_for(template: str, party_name: str, **extra: Any) -> str:
    return template.format(party_name=party_name, **extra)
