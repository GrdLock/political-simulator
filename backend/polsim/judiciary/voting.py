"""Deterministic pre-scores for the Court. The same formulas apply in every country; only the inputs differ.

P(strike) for a justice j on a case:
    s = -1.0 * (fit(j, law) - mean fit of the bench) - BENCH_LEAN - 0.6 * restraint(j) + 0.15 * (tags + [executive order]) - 0.15
        + 0.4 * prec * (0.5 + 0.5 * restraint(j)) + jitter(seat, tags) + legal_weakness(law)
    p = 1 / (1 + exp(-2.5 s))
Only the difference between a justice and the bench counts. The bench's average agreement with the law is replaced by
the constant BENCH_LEAN, the same in every country: otherwise a party whose factions agree more closely with each other
would see its laws survive more often, whatever the laws do.
fit is legislature.alignment.ideology_fit (justice ideology against the law's lever changes), restraint comes from the
justice's philosophy label (prompts.LABELS), and prec in -1..1 is the stare decisis term: tanh(0.8 * sum of
overlap-weighted earlier rulings on the same tags: strike +1, partial +0.5, uphold -1).
jitter is a fixed per-seat, per-tag-set offset (sd 0.3) from a stream without the country id, so each seat has stable
quirks that are the same in every country. Vote: strike when p >= 0.62; partial when 0.5 <= p < 0.62 and the law has two or more lever changes; else uphold.
"""

import math
import re

from ..common.rng import rng_for
from ..contracts.institutions import CourtCase, Precedent
from ..contracts.legislation import Law
from ..contracts.people import Justice
from ..contracts.world import CountryState
from .prompts import LABELS

SWING_MARGIN = 0.10
STRIKE_P = 0.62
BENCH_LEAN = 0.35
"""Deference of a bench to its own country's laws. Modeling assumption, close to the average fit seen across countries."""
RULING_VALUE = {"strike": 1.0, "partial": 0.5, "uphold": -1.0}


def label_of(j: Justice) -> str:
    return j.judicial_philosophy.split(":", 1)[0].strip()


def restraint(j: Justice) -> float:
    return LABELS.get(label_of(j), 0.0)


def precedent_lean(cs: CountryState, tags: list[str]) -> tuple[float, list[Precedent]]:
    """(prec in -1..1, matching precedents oldest first)."""
    tagset = set(tags)
    if not tagset:
        return 0.0, []
    hits: list[Precedent] = []
    acc = 0.0
    for p in cs.precedents:
        case = cs.cases.get(p.case_id)
        overlap = len(tagset & set(p.tags))
        if case is None or case.ruling is None or overlap == 0:
            continue
        hits.append(p)
        acc += RULING_VALUE[case.ruling] * overlap / len(tagset)
    return math.tanh(0.8 * acc), hits


def jitter(seed: int, seat: int, tags: list[str]) -> float:
    return 0.3 * float(rng_for(seed, f"court.jitter.{seat}.{'|'.join(sorted(tags))}", 0).standard_normal())


MERIT_MEAN, MERIT_SD = 0.25, 0.75


def legal_weakness(seed: int, law: Law) -> float:
    """How exposed a law is on legal grounds alone, shared by all justices. Depends only on what the law does, so the
    same law carries the same risk in every country. Modeling assumption: without it a court appointed by the governing
    party upholds everything that party passes."""
    key = "|".join(sorted(
        f"{ch.lever_id}{'+' if isinstance(ch.to_value, (int, float)) and isinstance(ch.from_value, (int, float)) and ch.to_value >= ch.from_value else '-'}"
        for ch in law.lever_changes
    ))
    return MERIT_MEAN + MERIT_SD * float(rng_for(seed, f"court.merit.{key}", 0).standard_normal())


def relative_fits(fits: dict[str, float]) -> dict[str, float]:
    """Each justice's fit measured from the bench average, plus the shared BENCH_LEAN."""
    if not fits:
        return {}
    mean = sum(fits.values()) / len(fits)
    return {k: v - mean + BENCH_LEAN for k, v in fits.items()}


def p_strike(j: Justice, fit: float, n_tags: int, executive_order: bool, prec: float, noise: float = 0.0) -> float:
    r = restraint(j)
    s = -1.0 * fit - 0.6 * r + 0.15 * (n_tags + (1 if executive_order else 0)) - 0.15 + 0.4 * prec * (0.5 + 0.5 * r) + noise
    return 1.0 / (1.0 + math.exp(-2.5 * s))


def vote_for(p: float, n_changes: int) -> str:
    if p >= STRIKE_P:
        return "strike"
    if p >= 0.5 and n_changes >= 2:
        return "partial"
    return "uphold"


def ruling_of(votes: dict[str, str]) -> tuple[str, int, int]:
    """(ruling, majority, minority). Strike and partial votes together beat uphold -> 'partial' unless strike alone wins."""
    n = len(votes)
    up = sum(1 for v in votes.values() if v == "uphold")
    st = sum(1 for v in votes.values() if v == "strike")
    pa = n - up - st
    if up * 2 >= n:
        return "uphold", up, n - up
    if st * 2 > n:
        return "strike", st, n - st
    return "partial", st + pa, up


def cert_grant_probability(fit: float, n_tags: int, executive_order: bool) -> float:
    """Chance-free score: a justice votes to hear the case when this is >= 0.5."""
    return 0.30 + 0.12 * n_tags + (0.10 if executive_order else 0.0) + 0.35 * abs(fit)


def constitution_index(text: str) -> dict[str, tuple[str, str]]:
    """tag -> (citation like 'Article I, clause 2', clause text) from data/constitution.md."""
    out: dict[str, tuple[str, str]] = {}
    heading = ""
    for line in text.splitlines():
        m = re.match(r"^##\s+(Article [IVX]+|Bill of Rights)", line)
        if m:
            heading = m.group(1)
            continue
        m = re.match(r"^(\d+)\.\s+(.*)", line)
        if m and heading:
            for tag in re.findall(r"`([a-z_]+)`", m.group(2)):
                out[tag] = (f"{heading}, clause {m.group(1)}", re.sub(r"\s*\(`[a-z_]+`\)", "", m.group(2)))
    return out


def cites_constitution(text: str, tags: list[str], index: dict[str, tuple[str, str]]) -> bool:
    low = text.lower()
    if re.search(r"article [ivx]+", low) or "bill of rights" in low:
        return True
    return any(t in low or t.replace("_", " ") in low for t in list(tags) + list(index))


def case_votes_summary(case: CourtCase) -> str:
    return f"{case.vote_split[0]}-{case.vote_split[1]}" if case.vote_split else ""
