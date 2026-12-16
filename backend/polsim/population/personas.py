"""Persona citizens sampled from the households, and short factual life events derived from household changes.

Everything about a persona except its id and country is a pure function of (seed, household id, household attributes at
sampling time), so the same households, names, traits and priorities appear in every country.
"""

from functools import lru_cache

import numpy as np

from ..common.rng import rng_for
from ..config import StaticData
from ..contracts.common import CountryId
from ..contracts.frame import EMPLOYED, LEANS, OUT_OF_LF, SECTORS, UNEMPLOYED, HouseholdFrame
from ..contracts.people import Citizen, LifeEvent
from .generation import RACE_BY_REGION, RACE_GROUPS, REGION_NAMES, URBAN_NAMES, adults_children
from .names import PERSONA_DIR, citizen_pools, make_citizen_name

AXES = ("market", "austerity", "tradition", "authority", "green")
EDU_LABEL = ("less than high school", "high school", "some college", "bachelor's degree", "graduate degree")
RACE_LABEL = {"white": "White", "black": "Black", "hispanic": "Hispanic", "asian": "Asian", "other": "Other"}

_LEAN_BASE = {
    "R": (0.40, 0.35, 0.40, 0.30, -0.30),
    "D": (-0.40, -0.35, -0.40, -0.10, 0.40),
    "L": (0.60, 0.50, -0.30, -0.50, -0.10),
    "I": (0.00, 0.00, 0.00, 0.05, 0.05),
}
_LEAN_SD = {"R": 0.28, "D": 0.28, "L": 0.25, "I": 0.40}

# Mild, symmetric salience tilts by lean (from the usual direction of issue-priority polling); weights multiply.
_LEAN_ISSUE_TILT: dict[str, dict[str, float]] = {
    "R": {"crime_safety": 1.25, "national_debt": 1.3, "taxes": 1.2, "energy": 1.2, "guns": 1.1, "business_climate": 1.15},
    "D": {"health_care": 1.2, "environment": 1.4, "inequality": 1.4, "education": 1.15, "civil_liberties": 1.15, "family_policy": 1.15},
    "L": {"taxes": 1.5, "civil_liberties": 1.6, "business_climate": 1.5, "drugs": 1.3, "national_debt": 1.3, "inequality": 0.7},
    "I": {"government_trust": 1.3, "cost_of_living": 1.1, "jobs_wages": 1.05},
}


@lru_cache(maxsize=1)
def _issues() -> tuple[list[str], list[str], np.ndarray]:
    from ..config import read_yaml

    items = read_yaml(PERSONA_DIR / "issues.yaml")["issues"]
    return [i["id"] for i in items], [i["label"] for i in items], np.array([float(i["weight"]) for i in items])


def _age_group(age: np.ndarray) -> np.ndarray:
    return np.where(age < 35, 0, np.where(age < 55, 1, 2))


def _largest_remainder(counts: np.ndarray, n: int) -> np.ndarray:
    exact = counts / counts.sum() * n
    base = np.floor(exact).astype(int)
    short = n - int(base.sum())
    if short > 0:
        order = np.argsort(-(exact - base), kind="stable")[:short]
        base[order] += 1
    return base


def _select(frame: HouseholdFrame, seed: int, n: int) -> tuple[np.ndarray, np.ndarray]:
    """Stratified sample (lean x age group x urbanicity), proportional allocation. Returns (household ids, weights)."""
    N = len(frame)
    n = min(n, N)
    stratum = frame.lean.astype(int) * 9 + _age_group(frame.age) * 3 + frame.urban.astype(int)
    sizes = np.bincount(stratum, minlength=36)
    alloc = np.minimum(_largest_remainder(sizes, n), sizes)
    u = rng_for(seed, "persona.select").random(N)
    chosen: list[np.ndarray] = []
    weights: list[np.ndarray] = []
    for s in np.flatnonzero(alloc > 0):
        members = np.flatnonzero(stratum == s)
        pick = members[np.argsort(u[members], kind="stable")[: alloc[s]]]
        chosen.append(pick)
        weights.append(np.full(len(pick), sizes[s] / (N * len(pick))))
    ids = np.concatenate(chosen) if chosen else np.zeros(0, dtype=int)
    w = np.concatenate(weights) if weights else np.zeros(0)
    order = np.argsort(ids)
    ids, w = ids[order], w[order]
    return ids, w / w.sum()


@lru_cache(maxsize=1)
def _factions() -> dict[str, list[dict]]:  # type: ignore[type-arg]
    from ..config import DATA, read_yaml

    out: dict[str, list[dict]] = {}  # type: ignore[type-arg]
    for f in read_yaml(DATA / "factions.yaml"):
        out.setdefault(f["party"], []).append(f)
    return out


def _nearest_faction(party: str, ideology: dict[str, float]) -> str:
    facs = _factions().get(party, [])
    return min(facs, key=lambda f: (sum((ideology.get(a, 0.0) - f["ideology"][a]) ** 2 for a in AXES), f["id"]))["id"] if facs else ""


_PARTY_NAME = {"R": "Republican Party", "D": "Democratic Party", "L": "Libertarian Party"}


def switch_persona(c: Citizen, new: str, month: int, static: StaticData | None = None) -> Citizen:
    old = c.party_id
    if old == new:  # the household changed hands earlier and the persona kept their own party
        return c
    c.party_id = new  # type: ignore[assignment]
    c.faction = _nearest_faction(new, c.ideology_vector)
    text = (
        f"Left the {_PARTY_NAME[old]} and is now an independent." if new == "I"
        else f"Joined the {_PARTY_NAME[new]}." if old == "I"
        else f"Left the {_PARTY_NAME[old]} and joined the {_PARTY_NAME[new]}."
    )
    c.life_feed = [*c.life_feed, LifeEvent(month=month, text=text, impact=0.0)][-12:]
    return c


def _ideology(rng: np.random.Generator, lean: str, age: int, urban: int, edu: int, ln_inc: float) -> dict[str, float]:
    """Party members scatter around one of their party's factions (drawn by faction size), so views span the party."""
    facs = _factions().get(lean, [])
    v = np.array(_LEAN_BASE[lean], dtype=np.float64)
    pick = float(rng.random())
    if facs:
        cum = np.cumsum([f["initial_share"] for f in facs])
        f = facs[min(int(np.searchsorted(cum, pick * cum[-1])), len(facs) - 1)]
        v = 0.8 * np.array([f["ideology"][a] for a in AXES])
    v[2] += 0.004 * (age - 45) + (0.12 if urban == 0 else -0.12 if urban == 2 else 0.0)
    v[4] += 0.08 if urban == 2 else -0.04 if urban == 0 else 0.0
    v[3] += -0.06 if edu >= 3 else 0.03 if edu == 0 else 0.0
    v[0] += 0.08 * float(np.clip(ln_inc, -1.5, 1.5))
    v += rng.normal(0.0, _LEAN_SD[lean], size=5)
    if rng.random() < 0.25:  # cross-pressured: one axis reverses partly
        j = int(rng.integers(5))
        v[j] *= -0.4
    return {a: round(float(x), 2) for a, x in zip(AXES, np.clip(v, -1.0, 1.0), strict=True)}


def _priorities(rng: np.random.Generator, lean: str, age: int, urban: int, emp: int, children: float, poor: bool) -> list[str]:
    ids, labels, base = _issues()
    w = base.copy()
    mult = {i: 1.0 for i in ids}
    for k, v in _LEAN_ISSUE_TILT[lean].items():
        mult[k] *= v
    if age >= 60:
        mult["retirement"] *= 2.0
        mult["health_care"] *= 1.5
    if age < 40:
        mult["housing"] *= 1.6
        mult["jobs_wages"] *= 1.2
    if children > 0:
        mult["education"] *= 1.5
        mult["family_policy"] *= 1.6
    if emp == UNEMPLOYED:
        mult["jobs_wages"] *= 2.0
    if poor:
        mult["cost_of_living"] *= 1.4
        mult["housing"] *= 1.2
    if urban == 2:
        mult["crime_safety"] *= 1.2
        mult["infrastructure"] *= 1.1
    if urban == 0:
        mult["energy"] *= 1.15
        mult["business_climate"] *= 1.1
    w = w * np.array([mult[i] for i in ids])
    score = np.log(w) + rng.gumbel(size=len(w))
    top = np.argsort(-score)[:3]
    return [labels[int(j)] for j in top]


def _article(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


def _persona(frame: HouseholdFrame, hid: int, seed: int, weight: float, country: CountryId, serial: int, med: float) -> Citizen:
    pools = citizen_pools()
    rng = rng_for(seed, f"persona.{hid}")
    age = int(frame.age[hid])
    sex = "female" if rng.random() < 0.5 else "male"
    region, urban, lean = int(frame.region[hid]), int(frame.urban[hid]), LEANS[int(frame.lean[hid])]
    group = RACE_GROUPS[min(int(np.searchsorted(np.cumsum(RACE_BY_REGION[region]), rng.random())), len(RACE_GROUPS) - 1)]
    name = make_citizen_name(rng, sex, age, group)
    emp = int(frame.employment[hid])
    sector = SECTORS[int(frame.sector[hid])]
    occ_pool: list[str] = pools["occupations"][sector]
    occupation = occ_pool[int(rng.integers(len(occ_pool)))]
    if emp == UNEMPLOYED:
        occupation = f"{occupation}, currently looking for work"
    elif emp == OUT_OF_LF:
        labels: list[str] = pools["retired_label"] if age >= 62 else pools["out_of_lf_label"]
        occupation = labels[int(rng.integers(len(labels)))]
    temperament: list[str] = pools["traits"]["temperament"]
    style: list[str] = pools["traits"]["style"]
    source: list[str] = pools["traits"]["source"]
    t = rng.choice(len(temperament), size=2, replace=False)
    personality = (
        f"{temperament[int(t[0])].capitalize()} and {temperament[int(t[1])]}; {style[int(rng.integers(len(style)))]}; "
        f"gets most news from {source[int(rng.integers(len(source)))]}."
    )
    net = float(frame.net_income[hid])
    _, children = adults_children(frame.size[hid : hid + 1], frame.age[hid : hid + 1])
    ln_inc = float(np.log(max(net, 1000.0) / med))
    ideology = _ideology(rng, lean, age, urban, int(frame.education[hid]), ln_inc)
    priorities = _priorities(rng, lean, age, urban, emp, float(children[0]), net < 0.6 * med)
    approval = float(np.clip(50.0 + rng.normal(0.0, 12.0), 15.0, 85.0))
    demographics: dict[str, str | int | float] = {
        "age": age, "sex": sex, "race_ethnicity": RACE_LABEL[group], "education": EDU_LABEL[int(frame.education[hid])],
        "occupation": occupation, "region": REGION_NAMES[region], "urbanicity": URBAN_NAMES[urban],
        "household_size": int(frame.size[hid]), "income": round(net, -1),
    }
    summary = (
        f"{age}-year-old {occupation} living in {_article(URBAN_NAMES[urban])} {URBAN_NAMES[urban]} area of the {REGION_NAMES[region]} region, "
        f"household of {int(frame.size[hid])}."
    )
    return Citizen(
        id=f"{country}-cit-{serial:04d}", country=country, household_id=hid, name=name, weight=float(weight),
        demographics=demographics, party_id=lean, faction=_nearest_faction(lean, ideology),  # type: ignore[arg-type]
        ideology_vector=ideology,
        issue_priorities=priorities, personality=personality, approval=round(approval, 1), memory_summary=summary,
    )


def sample_personas(frame: HouseholdFrame, country: CountryId, seed: int, n: int, static: StaticData | None = None) -> list[Citizen]:
    """Stratified persona sample; weights sum to 1. Ids are '{country}-cit-0001', in household-id order."""
    ids, w = _select(frame, seed, n)
    med = max(float(np.median(frame.net_income)), 1.0)
    return [_persona(frame, int(h), seed, float(wt), country, i + 1, med) for i, (h, wt) in enumerate(zip(ids, w, strict=True))]


# --------------------------------------------------------------------------- life events
def _money(x: float) -> str:
    return f"${x:,.0f}"


def life_events(before: HouseholdFrame, after: HouseholdFrame, household_id: int, month: int) -> list[LifeEvent]:
    """Short factual sentences from the difference between two frames for one household. A household that was
    replaced by turnover (its head is younger than before) yields nothing."""
    i = household_id
    if int(after.age[i]) < int(before.age[i]) or int(after.region[i]) != int(before.region[i]):
        return []
    out: list[LifeEvent] = []

    def add(text: str, impact: float) -> None:
        out.append(LifeEvent(month=month, text=text, impact=float(np.clip(impact, -1.0, 1.0))))

    e0, e1 = int(before.employment[i]), int(after.employment[i])
    age = int(after.age[i])
    if e0 != e1:
        if e0 == EMPLOYED and e1 == UNEMPLOYED:
            add("Lost a job and started looking for work.", -0.7)
        elif e0 == UNEMPLOYED and e1 == EMPLOYED:
            add("Found a new job.", 0.6)
        elif e0 == EMPLOYED and e1 == OUT_OF_LF:
            add("Retired from work." if age >= 60 else "Left the workforce.", 0.1 if age >= 60 else -0.3)
        elif e0 == UNEMPLOYED and e1 == OUT_OF_LF:
            add("Stopped looking for work.", -0.4)
        elif e0 == OUT_OF_LF and e1 == EMPLOYED:
            add("Started a new job.", 0.5)
        else:
            add("Started looking for work.", -0.1)

    n0, n1 = float(before.net_income[i]), float(after.net_income[i])
    if n0 > 0:
        ch = (n1 - n0) / n0
        if abs(ch) > 0.08:
            word = "rose" if ch > 0 else "fell"
            add(f"Household income {word} {abs(ch) * 100:.0f}% to {_money(n1)} a year.", 0.6 * ch / 0.3)

    if not before.insured[i] and after.insured[i]:
        add("Gained health insurance.", 0.4)
    elif before.insured[i] and not after.insured[i]:
        add("Lost health insurance.", -0.5)

    if after.crime_victim[i]:
        add("The household was the victim of a crime.", -0.8)

    dh = float(after.health[i]) - float(before.health[i])
    if dh <= -0.20:
        add("Health got noticeably worse.", -0.5)
    elif dh >= 0.20:
        add("Health improved noticeably.", 0.4)

    t0 = float(before.net_income[i] - before.market_income[i])
    t1 = float(after.net_income[i] - after.market_income[i])
    if age >= 62 and e1 == OUT_OF_LF and n0 > 0 and (t1 - t0) > 0.15 * n0:
        add("Started receiving a pension.", 0.5)
    return out
