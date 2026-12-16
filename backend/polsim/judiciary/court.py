"""Monthly court business: vacancies, nominations, confirmations, petitions, certiorari and decisions.

Order inside run_month: (1) Senate votes on nominees named last month, (2) scheduled retirements and deaths, (3) the
President nominates up to two people for empty seats, (4) certiorari votes on petitions filed last month, (5) decisions
on granted cases whose date has come, (6) new petitions. State lives only in CountryState (a pending nominee is a
Justice with active=False and confirmed_month=0), so a saved run resumes exactly.
"""

import math
from typing import Any

from ..clock import activity
from ..clock.calendar import month_of_year
from ..common.rng import rng_for
from ..contracts.common import CountryId
from ..contracts.institutions import CourtCase, JusticeOpinion, Precedent
from ..contracts.interfaces import SimContext
from ..contracts.legislation import CourtHistoryItem, Law
from ..contracts.people import Justice, Politician
from ..contracts.world import CountryState
from . import deps
from .prompts import (
    LABELS,
    NOMINEE_SYSTEM,
    OPINION_SYSTEM,
    CaseOpinions,
    NomineeProfile,
    SwingVote,
    nominee_prompt,
)
from .schedule import appointee_age, vacancy_at
from .voting import (
    SWING_MARGIN,
    cert_grant_probability,
    cites_constitution,
    constitution_index,
    jitter,
    label_of,
    legal_weakness,
    p_strike,
    precedent_lean,
    relative_fits,
    ruling_of,
    vote_for,
)

AXES = ("market", "austerity", "tradition", "authority", "green")
PETITION_WINDOW_MONTHS = 24
MAX_CASES_PER_YEAR = 2
MAX_NOMINATIONS_PER_MONTH = 2
RULING_WORD = {"uphold": ("uphold", "upheld", "valid", "constitutional"),
               "strike": ("strike", "struck", "void", "invalid", "unconstitutional"),
               "partial": ("partial", "part", "severable", "severed")}


def _clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def is_pending(j: Justice) -> bool:
    return not j.active and j.confirmed_month == 0


def active_justices(cs: CountryState) -> list[Justice]:
    return sorted((j for j in cs.justices.values() if j.active), key=lambda j: j.seat)


def next_id(cs: CountryState, c: CountryId, prefix: str, existing: Any) -> str:
    ids = existing if isinstance(existing, dict) else [getattr(x, "id", "") for x in existing]
    top = max((int(i.rsplit("-", 1)[-1]) for i in ids if i.rsplit("-", 1)[-1].isdigit()), default=0)
    return f"{c}-{prefix}-{top + 1:04d}"


# ----------------------------------------------------------------------------- nominations
def _fallback_label(ideology: dict[str, float], key: int) -> str:
    trad = ideology.get("tradition", 0.0)
    options = (
        ("Originalist", "Textualist") if trad > 0.3
        else ("Living constitutionalist", "Pragmatist") if trad < -0.3
        else ("Precedent-focused", "Restraint-minded")
    )
    return options[key % 2]


def _label_sentence(label: str) -> str:
    return {
        "Originalist": "Reads the Constitution according to its meaning when adopted.",
        "Textualist": "Gives the written text the greatest weight.",
        "Living constitutionalist": "Applies constitutional principles to present conditions.",
        "Pragmatist": "Weighs practical consequences alongside the text.",
        "Restraint-minded": "Defers to the elected branches unless the conflict is clear.",
        "Precedent-focused": "Treats earlier decisions of the Court as a strong guide.",
    }[label]


async def _nominate(ctx: SimContext, c: CountryId, president: Politician, seat: int, moderation: float) -> Justice:
    cs = ctx.country(c)
    from ..population.names import make_name

    rng = ctx.rng(f"court.nominee.{c}.{seat}")
    faction = ctx.static.factions.get(president.faction)
    base = faction.ideology if faction else president.ideology_vector
    ordinal = sum(1 for j in cs.justices.values() if j.seat == seat and not is_pending(j) and j.confirmed_month > 0)
    age = appointee_age(ctx.world.seed, seat, ordinal)
    sex = "male" if rng.random() < 0.5 else "female"
    name = make_name(rng, sex)
    ideology = {
        k: round(_clip((0.7 * base.get(k, 0.0) + 0.35 * float(rng.standard_normal())) * (1.0 - moderation), -1.0, 1.0), 3)
        for k in AXES
    }
    fb_label = _fallback_label(ideology, int(rng.integers(0, 2)))
    fb = NomineeProfile(
        bio=f"{name}, {age}, a lawyer and appellate judge nominated by President {president.name}.",
        philosophy_label=fb_label, philosophy=_label_sentence(fb_label),
    )

    def validate(out: NomineeProfile) -> list[str]:
        errs = []
        if out.philosophy_label not in LABELS:
            errs.append(f"philosophy_label must be one of {list(LABELS)}")
        if len(out.bio.split()) > 60:
            errs.append("bio over 60 words")
        return errs

    async with activity.activity(f"{cs.name}: nominee profile for seat {seat}"):
        prof = await ctx.llm.complete(
            "persona_generation", country=c, month=ctx.month, system=NOMINEE_SYSTEM,
            prompt=nominee_prompt(name, age, faction.name if faction else president.faction,
                                  list(faction.priorities) if faction else [], ideology),
            schema=NomineeProfile, fallback=lambda: fb, validate=validate,
        )
    label = prof.philosophy_label if prof.philosophy_label in LABELS else fb.philosophy_label
    sentence = prof.philosophy.strip() or _label_sentence(label)
    j = Justice(
        id=next_id(cs, c, "justice", cs.justices), country=c, name=name, seat=seat, appointed_by=president.id,
        appointed_by_name=president.name, confirmation_vote=(0, 0), confirmed_month=0,
        judicial_philosophy=f"{label}: {sentence}", ideology_vector=ideology, age=age, bio=prof.bio.strip() or fb.bio,
        active=False,
    )
    cs.justices[j.id] = j
    ctx.emit("justice.nominated", {"justice": j}, c)
    ctx.emit("headline", {"text": f"{president.name} nominates {j.name} to seat {seat} of the Supreme Court of {cs.name}",
                          "kind": "court", "ref_id": j.id}, c)
    return j


def _confirmation_prescore(nominee: Justice, president: Politician | None):  # type: ignore[no-untyped-def]
    """P(yea) for a senator: 0.15 + 0.7 * ideological similarity (1 = identical) + 0.2 for the President's party
    (-0.1 otherwise) - 0.15 * nominee extremity; same formula in every country."""
    extremity = sum(abs(v) for v in nominee.ideology_vector.values()) / max(len(nominee.ideology_vector), 1)

    def prescore(s: Politician) -> float:
        diff = sum(abs(nominee.ideology_vector.get(k, 0.0) - s.ideology_vector.get(k, 0.0)) for k in AXES) / (2 * len(AXES))
        same = president is not None and s.party == president.party
        return _clip(0.15 + 0.7 * (1.0 - diff) + (0.2 if same else -0.1) - 0.15 * extremity, 0.02, 0.98)

    return prescore


async def _confirm(ctx: SimContext, c: CountryId, j: Justice) -> bool:
    cs = ctx.country(c)
    president = cs.politicians.get(j.appointed_by)
    async with activity.activity(f"{cs.name}: Senate confirmation vote on {j.name}"):
        vote = await deps.hold_vote(
            ctx, c, chamber="senate", stage="confirmation", subject=f"Confirm {j.name} to the Supreme Court",
            prescore=_confirmation_prescore(j, president), threshold=0.5,
            context=f"Nominee {j.name}, {j.judicial_philosophy}. Nominated by {j.appointed_by_name}.",
        )
    if vote.result == "passed":
        j.active, j.confirmed_month, j.confirmation_vote = True, ctx.month, (vote.yeas, vote.nays)
        ctx.emit("justice.confirmed", {"justice": j}, c)
        ctx.emit("headline", {"text": f"Senate confirms {j.name} to the Supreme Court of {cs.name}, {vote.yeas}-{vote.nays}",
                              "kind": "court", "ref_id": j.id}, c)
        return True
    j.confirmation_vote = (vote.yeas, vote.nays)
    del cs.justices[j.id]
    ctx.emit("justice.rejected", {"justice": j}, c)
    ctx.emit("headline", {"text": f"Senate rejects {j.name} for the Supreme Court of {cs.name}, {vote.yeas}-{vote.nays}",
                          "kind": "court", "ref_id": j.id}, c)
    return False


def _vacate(ctx: SimContext, c: CountryId) -> None:
    cs = ctx.country(c)
    for j in active_justices(cs):
        reason = vacancy_at(ctx.world.seed, j.seat, ctx.month)
        if reason is None or j.confirmed_month >= ctx.month:
            continue
        j.active = False
        ctx.emit("justice.vacated", {"justice": j, "reason": reason}, c)
        verb = "dies" if reason == "death" else "retires from the Court"
        ctx.emit("headline", {"text": f"Justice {j.name} {verb} in {cs.name}; seat {j.seat} is open", "kind": "court",
                              "ref_id": j.id}, c)


async def _nominations(ctx: SimContext, c: CountryId) -> None:
    cs = ctx.country(c)
    n_seats = int(ctx.static.sim.get("judiciary", {}).get("seats", 9))
    president = cs.politicians.get(cs.institutions.president_id or "")
    if president is None:
        return
    held = {j.seat for j in cs.justices.values() if j.active or is_pending(j)}
    empty = [s for s in range(1, n_seats + 1) if s not in held]
    rejected = sum(1 for v in cs.votes.values() if v.stage == "confirmation" and v.result == "failed")
    moderation = min(0.12 * rejected, 0.5)
    for seat in empty[:MAX_NOMINATIONS_PER_MONTH]:
        await _nominate(ctx, c, president, seat, moderation)


# ----------------------------------------------------------------------------- petitions
def _opposition(cs: CountryState, law: Law) -> float:
    """Share of citizens opposed to the law's bill (0-1); 0.5 when unknown."""
    if law.bill_id:
        for poll in reversed(cs.polls):
            if law.bill_id in poll.bill_support:
                return _clip(1.0 - poll.bill_support[law.bill_id], 0.0, 1.0)
        stances = [(cit.weight, cit.stance_on_bills[law.bill_id]) for cit in cs.citizens.values()
                   if law.bill_id in cit.stance_on_bills]
        if stances:
            tot = sum(w for w, _ in stances)
            mean = sum(w * s for w, s in stances) / tot
            if any(s < 0 for _, s in stances) or mean < 0:
                return _clip((1.0 - mean) / 2.0, 0.0, 1.0)  # -1..1 scale
            return _clip(1.0 - mean, 0.0, 1.0)  # 0..1 support
    return 0.5


def challenge_probability(ctx: SimContext, cs: CountryState, law: Law) -> float:
    """Chance over the whole 24-month window that the law is challenged: sim.yaml base or tagged probability, scaled by
    0.5 + opposition (0.5..1.5) and by 1 + 0.25 per extra tag, capped at 0.9."""
    cfg = ctx.static.sim.get("judiciary", {})
    n = len(law.constitutional_tags)
    base = float(cfg.get("tagged_challenge_probability", 0.45)) if n else float(cfg.get("base_challenge_probability", 0.12))
    scale = (0.5 + _opposition(cs, law)) * (1.0 + 0.25 * max(n - 1, 0))
    return min(base * scale, 0.9)


def _challengeable(cs: CountryState, law: Law, month: int) -> bool:
    if law.status != "active" or not (law.constitutional_tags or law.source == "executive_order"):
        return False
    if not 0 < month - law.enacted_month <= PETITION_WINDOW_MONTHS:
        return False
    earlier = [x for x in cs.cases.values() if x.law_id == law.id]
    if not earlier:
        return True
    last = max(x.filed_month for x in earlier)
    return law.effective_month > last and law.enacted_month > last


def _case_name(law: Law) -> str:
    return f"Petitioners v. {law.title}"


def _file_petitions(ctx: SimContext, c: CountryId) -> None:
    cs = ctx.country(c)
    cert = int(ctx.static.sim.get("judiciary", {}).get("cert_votes", 4))
    if len(active_justices(cs)) < cert:
        return
    index = constitution_index(ctx.static.constitution)
    rng = ctx.rng(f"court.petition.{c}")
    for law_id in sorted(cs.laws):
        law = cs.laws[law_id]
        if not _challengeable(cs, law, ctx.month):
            continue
        draw = float(rng.random())
        recent = sum(1 for x in cs.cases.values() if x.stage != "denied" and x.filed_month > ctx.month - 12)
        if recent >= MAX_CASES_PER_YEAR:
            continue
        monthly = 1.0 - (1.0 - challenge_probability(ctx, cs, law)) ** (1.0 / PETITION_WINDOW_MONTHS)
        if draw >= monthly:
            continue
        tags = list(law.constitutional_tags) or ["separation_of_powers"]
        cites = [index[t][0] for t in tags if t in index]
        case = CourtCase(
            id=next_id(cs, c, "case", cs.cases), country=c, name=_case_name(law), law_id=law.id,
            question=f"Does {law.title} conflict with the Constitution ({', '.join(cites) or 'Article III'})?",
            constitutional_tags=tags, filed_month=ctx.month, stage="petition",
        )
        cs.cases[case.id] = case
        ctx.emit("case.updated", {"case": case}, c)
        ctx.emit("headline", {"text": f"Challenge filed against {law.title} in {cs.name}", "kind": "court", "ref_id": case.id}, c)


# ----------------------------------------------------------------------------- certiorari
def _fits(ctx: SimContext, cs: CountryState, law: Law | None, justices: list[Justice]) -> dict[str, float]:
    changes = law.lever_changes if law else []
    return {j.id: (deps.ideology_fit(j.ideology_vector, changes, ctx.static) if changes else 0.0) for j in justices}


def _cert(ctx: SimContext, c: CountryId) -> None:
    cs = ctx.country(c)
    need = int(ctx.static.sim.get("judiciary", {}).get("cert_votes", 4))
    justices = active_justices(cs)
    for case in sorted((x for x in cs.cases.values() if x.stage == "petition" and x.filed_month < ctx.month), key=lambda x: x.id):
        law = cs.laws.get(case.law_id)
        if law is None or law.status not in ("active", "partially_struck") or not justices:
            case.stage = "denied"
            ctx.emit("case.updated", {"case": case}, c)
            continue
        fits = _fits(ctx, cs, law, justices)
        eo = law.source == "executive_order"
        case.cert_votes = [j.id for j in justices if cert_grant_probability(fits[j.id], len(case.constitutional_tags), eo) >= 0.5]
        case.stage = "granted" if len(case.cert_votes) >= need else "denied"
        ctx.emit("case.updated", {"case": case}, c)
        if case.stage == "granted":
            ctx.emit("headline", {"text": f"Supreme Court of {cs.name} agrees to hear {case.name}", "kind": "court",
                                  "ref_id": case.id}, c)


def decision_month(ctx: SimContext, case: CourtCase) -> int:
    """Granted the month after filing; decision 3-9 months later (stateless: recomputed from the case id)."""
    d = int(rng_for(ctx.world.seed, f"court.delay.{case.id}", 0).integers(3, 10))
    return case.filed_month + 1 + d


# ----------------------------------------------------------------------------- decisions
def _fallback_text(kind: str, j: Justice, case: CourtCase, ruling: str, tags: list[str], index: dict[str, tuple[str, str]], law: Law | None) -> str:
    tag = next((t for t in tags if t in index), None)
    cite = f"Article III and {index[tag][0]} ({tag.replace('_', ' ')})" if tag else "Article III"
    title = law.title if law else "the challenged measure"
    phrase = {"uphold": "is valid and we uphold it", "strike": "is void and we strike it down",
              "partial": "is valid in part; we strike the provisions that exceed constitutional limits and sever the rest"}[ruling]
    if kind == "majority":
        body = (f"The question is whether {title} conflicts with the Constitution. Reading {cite} together with the "
                f"record before us and the Court's earlier rulings on these questions, we conclude that the measure {phrase}. "
                f"The government's stated purpose does not change the limit set by the text. Our task is to apply the "
                f"constitutional boundary as written, and the judgment follows from that boundary.")
    elif kind == "concurrence":
        body = (f"I join the judgment that {title} {phrase.split(';')[0]}, but I reach it by a narrower route. "
                f"The text of {cite} is sufficient by itself, and the Court need not say more about the wider doctrine "
                f"than this case requires. The decision should be read as limited to the provisions and facts presented "
                f"here, and it leaves later questions open for another day.")
    else:
        other = "uphold" if ruling != "uphold" else "strike"
        word = {"uphold": "valid", "strike": "in conflict with the Constitution"}[other]
        body = (f"I respectfully dissent. In my view {title} is {word}. {cite} does not support the Court's reading, and "
                f"the majority gives too little weight to the record and to the way the Court treated similar questions "
                f"before. The proper course is to apply the text and prior holdings as they stand, which leads to a "
                f"different judgment from the one announced today.")
    return body


def _good_text(text: str, case: CourtCase, index: dict[str, tuple[str, str]], word_check: tuple[str, ...] | None = None) -> bool:
    n = len(text.split())
    if not 60 <= n <= 100 or not cites_constitution(text, case.constitutional_tags, index):
        return False
    return word_check is None or any(w in text.lower() for w in word_check)


def _final_votes(pre: dict[str, str], swing_ids: set[str], out: CaseOpinions, allow_partial: bool) -> dict[str, str]:
    votes = dict(pre)
    legal = {"uphold", "strike"} | ({"partial"} if allow_partial else set())
    for s in out.swing_votes:
        if s.justice_id in swing_ids and s.vote in legal:
            votes[s.justice_id] = s.vote
    return votes


def _struck_levers(ctx: SimContext, law: Law, voters: list[Justice], votes: dict[str, str]) -> list[str]:
    """For a partial ruling: strike the lever changes the justices in the majority rate lowest (about half of them)."""
    changes = [ch for ch in law.lever_changes if ch.struck_month is None]
    if len(changes) < 2:
        return [ch.lever_id for ch in changes]
    side = [j for j in voters if votes[j.id] in ("strike", "partial")] or voters
    scored = []
    for i, ch in enumerate(changes):
        fit = sum(deps.ideology_fit(j.ideology_vector, [ch], ctx.static) for j in side) / len(side)
        scored.append((fit, i, ch.lever_id))
    scored.sort()
    k = max(1, min(len(changes) - 1, math.ceil(len(changes) / 2)))
    return [lid for _, _, lid in scored[:k]]


async def _decide(ctx: SimContext, c: CountryId, case: CourtCase) -> None:
    cs = ctx.country(c)
    law = cs.laws.get(case.law_id)
    justices = active_justices(cs)
    if law is None or law.status not in ("active", "partially_struck") or not justices:
        case.stage = "denied"  # moot: the law is gone or the Court has no members
        ctx.emit("case.updated", {"case": case}, c)
        return
    index = constitution_index(ctx.static.constitution)
    eo = law.source == "executive_order"
    prec, prior = precedent_lean(cs, case.constitutional_tags)
    fits = _fits(ctx, cs, law, justices)
    n_changes = len([ch for ch in law.lever_changes if ch.struck_month is None])
    allow_partial = n_changes >= 2
    weakness = legal_weakness(ctx.world.seed, law)
    rel = relative_fits(fits)
    p = {
        j.id: p_strike(j, rel[j.id], len(case.constitutional_tags), eo, prec,
                       jitter(ctx.world.seed, j.seat, case.constitutional_tags) + weakness)
        for j in justices
    }
    pre = {j.id: vote_for(p[j.id], n_changes) for j in justices}
    swing = sorted((j for j in justices if abs(p[j.id] - 0.5) < SWING_MARGIN), key=lambda j: (abs(p[j.id] - 0.5), j.seat))[:4]
    swing_ids = {j.id for j in swing}
    by_id = {j.id: j for j in justices}

    def fixed_summary() -> str:
        fixed = [v for k, v in pre.items() if k not in swing_ids]
        return ", ".join(f"{w}: {fixed.count(w)}" for w in ("uphold", "strike", "partial"))

    def fallback() -> CaseOpinions:
        return CaseOpinions(swing_votes=[SwingVote(justice_id=j.id, vote=pre[j.id]) for j in swing])

    def authors(votes: dict[str, str]) -> tuple[Justice, Justice | None, Justice | None]:
        ruling, _, _ = ruling_of(votes)
        maj = [j for j in justices if _side(votes[j.id], ruling)]
        mino = [j for j in justices if not _side(votes[j.id], ruling)]
        author = min(maj, key=lambda j: (j.confirmed_month, j.seat))
        dis = min(mino, key=lambda j: (j.confirmed_month, j.seat)) if mino else None
        conc = None
        rest = [j for j in maj if j.id != author.id]
        if rest:
            mean = sum(p[j.id] for j in maj) / len(maj)
            cand = max(rest, key=lambda j: (abs(p[j.id] - mean), -j.seat))
            if abs(p[cand.id] - mean) >= 0.12 and label_of(cand) != label_of(author):
                conc = cand
        return author, conc, dis

    def validate(out: CaseOpinions) -> list[str]:
        votes = _final_votes(pre, swing_ids, out, allow_partial)
        ruling, _, mino = ruling_of(votes)
        _, conc, dis = authors(votes)
        errs = []
        if not _good_text(out.majority_opinion, case, index, RULING_WORD[ruling]):
            errs.append(f"majority_opinion must be 60-100 words, cite an Article or tag, and state the ruling ({ruling})")
        if conc is not None and out.concurrence and not _good_text(out.concurrence, case, index):
            errs.append("concurrence must be 60-100 words and cite an Article or tag")
        if dis is not None and not _good_text(out.dissent, case, index):
            errs.append("dissent must be 60-100 words and cite an Article or tag")
        return errs

    def rows() -> str:
        return "\n".join(
            f"- {j.id} (seat {j.seat}, {label_of(j)}): pre-score P(strike) {p[j.id]:.2f}, leaning {pre[j.id]}"
            f"{' [SWING]' if j.id in swing_ids else ''}" for j in justices
        )

    clause_lines = "\n".join(f"- {t}: {index[t][0]}: {index[t][1]}" for t in case.constitutional_tags if t in index) or \
        "- Article III, clause 2: the Court may hold void any law or order that conflicts with this Constitution, in whole or in part."
    prior_lines = "\n".join(f"- {x.case_name}: {cs.cases[x.case_id].ruling} ({x.holding[:120]})" for x in prior[-3:]) or "none"
    prompt = (
        f"Case: {case.name}\nQuestion: {case.question}\nLaw: {law.title}. {law.summary[:300]}\n"
        f"Lever changes: {', '.join(ch.lever_id for ch in law.lever_changes)}\nExecutive order: {'yes' if eo else 'no'}\n"
        f"Clauses:\n{clause_lines}\nEarlier rulings on the same tags:\n{prior_lines}\nJustices:\n{rows()}\n"
        f"Votes already fixed (non-swing): {fixed_summary()}. Swing justices choose uphold, strike"
        f"{', or partial' if allow_partial else ''}.\n"
        'Return {"swing_votes":[{"justice_id":...,"vote":...}],"majority_opinion":...,"concurrence":... (may be empty),'
        '"dissent":...}.'
    )
    async with activity.activity(f"{cs.name}: Supreme Court opinions in {case.name}"):
        out = await ctx.llm.complete(
            "justice_opinion", country=c, month=ctx.month, system=OPINION_SYSTEM, prompt=prompt, schema=CaseOpinions,
            fallback=fallback, validate=validate,
        )
    votes = _final_votes(pre, swing_ids, out, allow_partial)
    ruling, maj_n, min_n = ruling_of(votes)
    author, conc, dis = authors(votes)

    def pick(text: str, kind: str, j: Justice, check: tuple[str, ...] | None) -> str:
        return text.strip() if _good_text(text.strip(), case, index, check) else _fallback_text(kind, j, case, ruling, case.constitutional_tags, index, law)

    texts: list[tuple[str, Justice, str]] = [("majority", author, pick(out.majority_opinion, "majority", author, RULING_WORD[ruling]))]
    if conc is not None:
        texts.append(("concurrence", conc, pick(out.concurrence, "concurrence", conc, None)))
    if dis is not None:
        texts.append(("dissent", dis, pick(out.dissent, "dissent", dis, None)))

    case.ruling = ruling  # type: ignore[assignment]
    case.stage, case.decided_month, case.vote_split = "decided", ctx.month, (maj_n, min_n)
    case.cited_precedents = [x.id for x in prior[-3:]]
    for kind, j, text in texts:
        op = JusticeOpinion(
            id=f"{case.id}-op-{len(case.opinions) + 1}", case_id=case.id, justice_id=j.id, kind=kind,  # type: ignore[arg-type]
            vote=votes[j.id], text=text,  # type: ignore[arg-type]
        )
        case.opinions.append(op)
        by_id[j.id].opinion_ids.append(op.id)
    first = lambda t: (t.split(". ")[0].strip().rstrip(".") + ".")[:220]  # noqa: E731
    case.majority_summary = first(texts[0][2])
    case.dissent_summary = first(texts[-1][2]) if dis is not None else ""

    change = "enacted"
    if ruling == "strike":
        case.struck_levers = [ch.lever_id for ch in law.lever_changes if ch.struck_month is None]
        law.status, law.ended_month, change = "struck", ctx.month, "struck"
    elif ruling == "partial":
        case.struck_levers = _struck_levers(ctx, law, justices, votes)
        for ch in law.lever_changes:
            if ch.lever_id in case.struck_levers and ch.struck_month is None:
                ch.struck_month = ctx.month
        law.status, change = "partially_struck", "partially_struck"
        if all(ch.struck_month is not None for ch in law.lever_changes):
            law.status, law.ended_month, change = "struck", ctx.month, "struck"
    law.court_history.append(CourtHistoryItem(case_id=case.id, month=ctx.month, ruling=ruling, summary=case.majority_summary))

    tags = ", ".join(case.constitutional_tags)
    holding = {"uphold": f"Upheld {law.title} against challenges under {tags}",
               "strike": f"Struck down {law.title} under {tags}",
               "partial": f"Struck levers {', '.join(case.struck_levers)} of {law.title} under {tags}; remainder stands"}[ruling]
    precedent = Precedent(
        id=next_id(cs, c, "prec", cs.precedents), country=c, case_id=case.id, case_name=case.name, month=ctx.month,
        tags=list(case.constitutional_tags), holding=f"{holding} ({maj_n}-{min_n}). {case.majority_summary}"[:400],
    )
    cs.precedents.append(precedent)
    ctx.emit("case.updated", {"case": case}, c)
    ctx.emit("law.updated", {"law": law, "change": change}, c)
    ctx.emit("precedent.added", {"precedent": precedent}, c)
    verb = {"uphold": "upholds", "strike": "strikes down", "partial": "strikes part of"}[ruling]
    ctx.emit("headline", {"text": f"Supreme Court of {cs.name} {verb} {law.title}, {maj_n}-{min_n}", "kind": "ruling",
                          "ref_id": case.id}, c)


def _side(vote: str, ruling: str) -> bool:
    """Is a justice's vote on the winning side of `ruling`?"""
    if ruling == "uphold":
        return vote == "uphold"
    if ruling == "strike":
        return vote == "strike"
    return vote in ("strike", "partial")


# ----------------------------------------------------------------------------- entry point
async def run_month(ctx: SimContext, c: CountryId) -> None:
    cs = ctx.country(c)
    if month_of_year(ctx.month) == 1 and ctx.month > 1:
        for j in cs.justices.values():
            if j.active:
                j.age += 1
    for j in sorted((x for x in cs.justices.values() if is_pending(x)), key=lambda x: x.id):
        await _confirm(ctx, c, j)
    _vacate(ctx, c)
    await _nominations(ctx, c)
    _cert(ctx, c)
    for case in sorted((x for x in cs.cases.values() if x.stage == "granted"), key=lambda x: x.id):
        if ctx.month >= decision_month(ctx, case):
            await _decide(ctx, c, case)
    _file_petitions(ctx, c)

