"""Statistical electorate: how the national mood, the households and the citizens' priorities turn into vote shares.

Every coefficient is a modeling assumption chosen for plausible magnitudes (incumbents win most races at a neutral
mood, a strongly negative mood costs them the majority); none feeds an outcome metric.

Turnout (general election, 0-1):
    base 0.62 when the presidency is on the ballot, else 0.48
    + 0.0012 per index point of `lib_voting_access` above 50 (+6 points at 100)
    - 0.012 when `lib_voter_id` is on (small, published estimates are 0-2 points)
    + 0.08 * (competitiveness - 0.5), competitiveness = mean of 1 - |margin| over contested races, scaled to 0-1
    + 0.0015 per point of trust in government above 40
    clipped to 0.30-0.85. Primary turnout is 55% of the general figure.
"""

from dataclasses import dataclass, field

import numpy as np

from ..contracts.frame import LEANS, HouseholdFrame
from ..contracts.metrics import Faction
from ..contracts.people import Citizen, DistrictProfile
from ..contracts.world import CountryState
from .util import clip, district_axes, dot, softmax

ISSUE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "jobs and wages": ("job", "wage", "worker"),
    "cost of living and prices": ("cost", "price", "growth"),
    "health care costs and coverage": ("health",),
    "housing costs": ("housing", "zoning"),
    "crime and public safety": ("law and order", "safety", "police"),
    "schools and education": ("education", "school"),
    "taxes": ("tax",),
    "the national debt and deficits": ("budget", "deficit", "debt", "spending"),
    "retirement security": ("earned benefit", "retire", "pension"),
    "environment and climate": ("climate", "environment", "clean energy"),
    "energy prices and supply": ("energy",),
    "civil liberties and privacy": ("liberties", "civil rights", "self-defense"),
    "honesty and accountability in government": ("accountab", "abolish agencies"),
    "drug policy and addiction": ("drug", "criminal justice"),
    "gun policy": ("self-defense", "gun"),
    "child care and family policy": ("family",),
    "small business and regulation": ("business", "deregulation", "regulat"),
    "social and cultural issues": ("religious", "sanctity", "faith"),
    "roads, transit and utilities": ("infrastructure",),
    "income and wealth gaps": ("inequality", "wealth"),
}


@dataclass
class Candidate:
    key: str
    name: str
    party: str
    faction: str
    age: int
    ideology: dict[str, float]
    ambition: float
    approval: float
    person_id: str | None = None
    """Existing politician this candidate is (incumbent, or a vice president running for the top job)."""
    incumbent: bool = False
    """Holds this seat now."""
    pitch: str = ""


@dataclass
class Climate:
    """National conditions for one election night."""

    mood: float
    """-1 (satisfied) .. +1 (dissatisfied with the government). From the approval metric and the economy."""
    fit: dict[str, float]
    """faction id -> match between its priorities and citizens' top issues (0..1)."""
    lean: dict[str, float]
    """Participation-weighted lean shares from the household frame."""
    gov_party: str | None
    levers: dict[str, float] = field(default_factory=dict)
    party_mean: dict[str, dict[str, float]] = field(default_factory=dict)
    """party -> share-weighted mean faction ideology; local fit is measured against it."""
    prior: dict[str, float] = field(default_factory=dict)
    """faction id -> 0.4 * ln(initial_share * factions in the party): keeps primaries anchored to the base mix."""


def economy_score(cs: CountryState, month: int | None = None) -> float:
    """Balanced-preset economy category score at the latest snapshot at or before `month` (100 = baseline)."""
    best = None
    for s in cs.scores:
        if (month is None or s.month <= month) and "economy" in s.category_scores:
            best = s.category_scores["economy"]
    return 100.0 if best is None else float(best)


def national_mood(cs: CountryState, month: int) -> float:
    """Approval below 50 and an economy score below the one at the last election raise the mood."""
    approval = float(cs.metrics.get("approval", 50.0))
    last = max((e.month for e in cs.elections), default=None)
    ref = economy_score(cs, last) if last is not None else 100.0
    delta = (economy_score(cs, month) - ref) / 20.0
    return clip(0.6 * (50.0 - approval) / 25.0 - 0.4 * delta, -1.0, 1.0)


PUNISH = 3.0
"""How much harder dissatisfaction counts than satisfaction when several parties compete."""
COORDINATION = 0.6
"""Share of the weaker challengers' supporters who back the strongest challenger when dissatisfaction is at its highest."""


def verdict(mood: float) -> float:
    """Voters punish a poor record more than they reward a good one. The same rule for whichever party governs."""
    return mood if mood <= 0 else min(PUNISH * mood, 1.0)


def coordinate(shares: dict[str, float], gov_key: str | None, mood: float) -> dict[str, float]:
    """Voters who want a change avoid splitting their vote: some move to the challenger with the best chance.
    `shares` maps candidate key to vote share; `gov_key` is the governing party's candidate."""
    rivals = [p for p in shares if p != gov_key]
    if mood <= 0 or gov_key not in shares or len(rivals) < 2:
        return shares
    best = max(rivals, key=lambda p: (shares[p], p))
    out = dict(shares)
    for p in rivals:
        if p != best:
            moved = shares[p] * COORDINATION * min(mood, 1.0)
            out[p] -= moved
            out[best] += moved
    return out


def issue_fit(factions: list[Faction], citizens: list[Citizen]) -> dict[str, float]:
    out = {f.id: 0.0 for f in factions}
    total = sum(c.weight for c in citizens)
    if total <= 0:
        return out
    for f in factions:
        text = " ".join(f.priorities).lower()
        acc = 0.0
        for c in citizens:
            for rank, issue in enumerate(c.issue_priorities[:3]):
                kws = ISSUE_KEYWORDS.get(issue.lower(), ())
                if any(k in text for k in kws):
                    acc += c.weight * (3 - rank) / 6.0
        out[f.id] = acc / total
    return out


def zscores(values: dict[str, float]) -> dict[str, float]:
    if not values:
        return {}
    arr = np.array(list(values.values()))
    mu, sd = float(arr.mean()), float(arr.std())
    return {k: (v - mu) / (sd + 0.1) for k, v in values.items()}


def weighted_lean(frame: HouseholdFrame | None, access: float, fallback: dict[str, float]) -> dict[str, float]:
    """Lean shares among likely voters: older households vote more often, and easier voting access narrows the gap."""
    if frame is None or len(frame) == 0:
        return dict(fallback)
    young = 0.65 + 0.0035 * (access - 50.0)
    w = np.where(frame.age < 35, young, np.where(frame.age < 55, 0.95, 1.2))
    w = w * np.where(frame.urban == 2, 0.98, 1.0)
    tot = float(w.sum())
    return {k: float(w[frame.lean == i].sum() / tot) for i, k in enumerate(LEANS)}


def district_lean(d: DistrictProfile, national: dict[str, float], baseline: dict[str, float]) -> dict[str, float]:
    """District profile lean shifted by how far the national electorate has moved from the baseline mix."""
    raw = {k: d.lean.get(k, 0.0) * national.get(k, baseline[k]) / max(baseline[k], 1e-6) for k in LEANS}
    tot = sum(raw.values()) or 1.0
    return {k: v / tot for k, v in raw.items()}


def primary_shares(
    cands: list[Candidate], climate: Climate, district: DistrictProfile, mood: float, rng: np.random.Generator,
    open_seat_bonus: float = 0.0,
) -> dict[str, float]:
    """Vote shares among the governing party's primary voters (locked mode)."""
    axes = district_axes(district)
    fit_z = zscores({c.key: climate.fit.get(c.faction, 0.0) for c in cands})
    u = []
    for c in cands:
        v = 0.2 * fit_z.get(c.key, 0.0) + 0.5 * local_fit(c.ideology, climate.party_mean.get(c.party, {}), axes) + climate.prior.get(c.faction, 0.0) + float(rng.normal(0.0, 0.3))
        if c.incumbent:
            v += 0.9 + 0.8 * (c.approval - 50.0) / 50.0 - 1.3 * mood
        else:
            v += 0.25 * mood + open_seat_bonus
        u.append(v)
    return dict(zip((c.key for c in cands), softmax(u), strict=True))


def local_fit(ideology: dict[str, float], party_mean: dict[str, float], axes: dict[str, float]) -> float:
    """How much better than the party's average faction an ideology fits the district."""
    return dot({k: ideology.get(k, 0.0) - party_mean.get(k, 0.0) for k in axes}, axes)


def general_shares(
    cands: list[Candidate], lean: dict[str, float], gov_party: str | None, mood: float, fit: dict[str, float],
    rng: np.random.Generator,
) -> dict[str, float]:
    """Plurality contest with one candidate per party. Government-party partisans defect when the mood is negative
    toward it; independents (and defectors) pick by candidate quality and the same mood."""
    parties = [c.party for c in cands]
    base = {p: lean.get(p, 0.0) for p in parties}
    pool = lean.get("I", 0.0)
    if gov_party in base:
        defect = clip(0.45 * mood, -0.08, 0.40)
        lost = base[gov_party] * defect
        base[gov_party] -= lost
        pool += lost
    fz = zscores({c.key: fit.get(c.faction, 0.0) for c in cands})
    qual = []
    for c in cands:
        q = 0.3 * fz.get(c.key, 0.0) + float(rng.normal(0.0, 0.12))
        if c.incumbent:
            q += 0.3 + 0.6 * (c.approval - 50.0) / 50.0
        if c.party == gov_party:
            q -= 1.4 * mood
        qual.append(0.9 * q)
    ind = softmax(qual)
    raw = [max(base[c.party] + pool * w, 1e-4) * float(np.exp(rng.normal(0.0, 0.04))) for c, w in zip(cands, ind, strict=True)]
    tot = sum(raw)
    return {c.key: v / tot for c, v in zip(cands, raw, strict=True)}


def turnout(levers: dict[str, float], trust: float, competitiveness: float, presidential: bool) -> float:
    access = float(levers.get("lib_voting_access", 50.0))
    voter_id = bool(levers.get("lib_voter_id", 0.0))
    t = 0.62 if presidential else 0.48
    t += 0.0012 * (access - 50.0) - (0.012 if voter_id else 0.0)
    t += 0.08 * (competitiveness - 0.5) + 0.0015 * (trust - 40.0)
    return clip(t, 0.30, 0.85)
