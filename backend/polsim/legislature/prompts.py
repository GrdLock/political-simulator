"""Prompt templates for the legislature. One template for every country; only party, faction and persona fields vary.
Wording is descriptive and never praises or disparages an ideology."""

from collections.abc import Mapping

from ..contracts.common import LeverValue
from ..contracts.interfaces import SimContext
from ..contracts.legislation import Bill, LeverChange
from ..contracts.people import Politician
from ..contracts.policy import PolicyLever
from .util import fmt_num

VOTE_SYSTEM = (
    "You decide how individual legislators vote on a bill. Each legislator has a faction, party, district and a "
    "pre-computed chance of voting yes. Use the chance as a guide, not a rule. Reply with JSON only: "
    '{"votes":[{"id":"...","vote":"yea|nay|abstain","reason":"one short sentence"}]} with one entry per id.'
)


def persona_line(ctx: SimContext, p: Politician) -> str:
    f = ctx.static.factions.get(p.faction)
    top = sorted(p.ideology_vector.items(), key=lambda kv: -abs(kv[1]))[:2]
    axes = ", ".join(f"{a} {v:+.1f}" for a, v in top)
    return (
        f"{p.id}: {f.name if f else p.faction} ({p.party}); axes {axes}; urban {p.district_profile.urban_share:.0%}; "
        f"approval {p.approval:.0f}"
    )


def vote_prompt(
    ctx: SimContext, subject: str, context: str, members: list[Politician], probs: Mapping[str, float]
) -> str:
    rows = "\n".join(f"- {persona_line(ctx, p)}; chance yes {probs[p.id]:.0%}" for p in members)
    return f"Vote on: {subject}\n{context}\nLegislators:\n{rows}"


COMPILE_SYSTEM = (
    "You convert the text of a bill into exact policy-lever settings. Use only the levers listed. Copy the numbers "
    "from the bill text exactly; do not change units. Reply with JSON only: "
    '{"changes":[{"lever_id":"...","to_value":number|"text"|true|false,"phase_in_years":number}]}. '
    "Include one entry per lever the bill changes and nothing else: use the final value, list each lever once, and "
    "leave out every lever that keeps its current value. phase_in_years is a number of years from 0 to 10, not a date."
)


def lever_line(lever: PolicyLever, cur: LeverValue) -> str:
    if lever.type == "continuous":
        rng = f"range {fmt_num(lever.min or 0.0)} to {fmt_num(lever.max or 0.0)}"
    elif lever.type == "categorical":
        rng = f"one of {lever.allowed_values}"
    else:
        rng = "true or false"
    unit = f" {lever.unit}" if lever.unit else ""
    return f"- {lever.id} ({lever.name}{'; ' + unit.strip() if unit else ''}); {rng}; now {fmt_num(cur)}"


def compile_prompt(
    bill: Bill, levers: list[PolicyLever], current: Mapping[str, LeverValue], expected: list[LeverChange] | None
) -> str:
    rows = "\n".join(lever_line(lv, current.get(lv.id, lv.baseline_value)) for lv in levers)
    return f"Bill: {bill.title}\nText: {bill.text}\nLevers:\n{rows}"


DRAFT_SYSTEM = (
    "You write the text of a bill as a legislative drafter. Write 80 to 150 words of plain statutory text, with "
    "short numbered sections, that state the concrete numbers and units from the instructions. Do not argue for or "
    'against the bill. Reply with JSON only: {"title":"short title","summary":"one sentence","text":"..."}.'
)


def draft_prompt(
    ctx: SimContext, sponsor: Politician, title_hint: str, targets: list[tuple[PolicyLever, LeverValue, LeverValue, float]],
    free_levers: list[tuple[PolicyLever, LeverValue]], errors: list[str] | None = None, repeal_of: str = "",
) -> str:
    f = ctx.static.factions.get(sponsor.faction)
    lines = []
    for lv, cur, to, ph in targets:
        unit = f" {lv.unit}" if lv.unit else ""
        lines.append(f"- {lv.name} ({lv.id}): from {fmt_num(cur)}{unit} to {fmt_num(to)}{unit}, phased in over {ph:g} years")
    for lv, cur in free_levers:
        unit = f" {lv.unit}" if lv.unit else ""
        rng = f"{fmt_num(lv.min or 0.0)} to {fmt_num(lv.max or 0.0)}" if lv.type == "continuous" else ""
        lines.append(f"- {lv.name} ({lv.id}): now {fmt_num(cur)}{unit}; allowed {rng}; choose a concrete new value")
    extra = f"\nThis bill repeals: {repeal_of}." if repeal_of else ""
    fix = ("\nFix these problems: " + "; ".join(errors)) if errors else ""
    return (
        f"Sponsor: {sponsor.name}, {f.name if f else sponsor.faction} ({sponsor.party}).\nBill idea: {title_hint}."
        f"{extra}\nProvisions:\n" + "\n".join(lines) + fix
    )


AMEND_SYSTEM = (
    "You propose committee amendments to a bill. An amendment moves one number in the bill to another value within "
    "the limits given for it. Propose between 0 and 2 amendments; propose none when the bill is acceptable as is. "
    'Reply with JSON only: {"amendments":[{"lever_id":"...","new_value":number,"text":"one sentence reason"}]}.'
)


def amend_prompt(
    ctx: SimContext, bill: Bill, rows: list[tuple[PolicyLever, LeverValue, tuple[float, float]]], members: list[Politician]
) -> str:
    ppl = "; ".join(persona_line(ctx, p) for p in members[:3])
    lv = "\n".join(
        f"- {lever.id} ({lever.name}, {lever.unit}): bill sets {fmt_num(v)}; an amended number must be "
        f"between {fmt_num(lo)} and {fmt_num(hi)}"
        for lever, v, (lo, hi) in rows
    )
    return f"Bill: {bill.title}\n{bill.summary}\nNumbers in the bill:\n{lv}\nCommittee members: {ppl}"


DEBATE_SYSTEM = (
    "You write short floor-debate excerpts for a legislature. Each excerpt is 1 to 2 sentences in the speaker's own "
    "voice and states a reason connected to their faction's stated priorities. Reply with JSON only: "
    '{"excerpts":[{"speaker_id":"...","stance":"for|against|mixed","text":"..."}]} with one entry per speaker.'
)


def debate_prompt(ctx: SimContext, bill: Bill, speakers: list[tuple[Politician, str]]) -> str:
    rows = "\n".join(
        f"- {p.id}: {p.name}, {ctx.static.factions[p.faction].name if p.faction in ctx.static.factions else p.faction}; "
        f"priorities {', '.join(ctx.static.factions[p.faction].priorities[:3]) if p.faction in ctx.static.factions else 'none'}; "
        f"intends to vote {side}"
        for p, side in speakers
    )
    return f"Bill: {bill.title}\nSummary: {bill.summary}\nSpeakers:\n{rows}"


STRATEGY_SYSTEM = (
    "You are the legislative leader of a governing coalition choosing the bills to bring forward this year. Pick up "
    "to 6 ids from the candidate list that best fit your faction's priorities, public concerns and current "
    "conditions. You may also name one original idea that is not on the list with up to 3 lever ids. Reply with JSON "
    'only: {"priorities":["id",...],"original_idea":"","original_levers":["lever_id"]}. Leave original_idea empty '
    "to skip it."
)


def strategy_prompt(
    ctx: SimContext, leader: Politician | None, shortlist: list[tuple[str, str, str, float, str]],
    issues: list[str], conditions: list[str],
) -> str:
    f = ctx.static.factions.get(leader.faction) if leader else None
    who = f"{leader.name}, {f.name} ({leader.party})" if leader and f else "the leadership"
    rows = "\n".join(
        f"- {eid}: {name} [{domain}] faction support {sup:.0%}; {note}" for eid, name, domain, sup, note in shortlist
    )
    return (
        f"Leader: {who}\nPublic concerns: {', '.join(issues) or 'none recorded'}\n"
        f"Conditions: {'; '.join(conditions) or 'near baseline'}\nCandidates:\n{rows}"
    )


PRESIDENT_SYSTEM = (
    "You are the head of government deciding whether to sign or veto a bill that passed the legislature. Weigh the "
    "bill's provisions and cost against your faction's priorities. Judge the bill as a whole: a veto is for a bill that "
    "works against your priorities, not for one that leaves some of them unaddressed. Congress can override a veto. "
    "The staff review estimates how well the bill fits your record; you may disagree with it. Reply with JSON only: "
    '{"decision":"sign|veto","message":"one or two sentences explaining the decision"}.'
)


def _fit_words(p: float) -> str:
    """Words for the formula's estimate that this President would sign. Same thresholds for every party."""
    for limit, words in ((0.8, "good fit with your priorities"), (0.6, "mostly fits your priorities"), (0.4, "mixed fit")):
        if p >= limit:
            return words
    return "poor fit with your priorities"


def president_prompt(ctx: SimContext, president: Politician, bill: Bill, changes: list[LeverChange], cost: float, fit: float) -> str:
    f = ctx.static.factions.get(president.faction)
    prov = "; ".join(
        f"{ctx.static.levers[ch.lever_id].name} {fmt_num(ch.from_value)} to {fmt_num(ch.to_value)}" for ch in changes[:6]
    )
    return (
        f"President: {president.name}, {f.name if f else president.faction} ({president.party}); priorities "
        f"{', '.join(f.priorities[:4]) if f else 'none'}.\nBill: {bill.title}\nSummary: {bill.summary}\n"
        f"Provisions: {prov}\nDeficit change: {cost:+.2f}% of GDP per year\n"
        f"Staff review: {_fit_words(fit)}"
    )
