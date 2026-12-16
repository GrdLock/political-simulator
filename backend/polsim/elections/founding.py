"""Month 0: seat the founding government.

Parity rule: districts, member names, ages, ambition, temperament noise, prior terms and interests come from streams
that do not contain the country id, so Country R, D and L start with the same seats and the same people. Only party,
faction and the resulting ideology vector differ. Faction choice uses a country-specific stream and leans on the
district profile: each faction's quota (its `initial_share` of the seats) is filled with the districts that fit it best.
"""

import numpy as np

from ..common.rng import rng_for
from ..contracts.common import CountryId
from ..contracts.interfaces import SimContext
from ..contracts.metrics import Faction
from ..contracts.people import DistrictProfile, Politician
from ..population.names import make_name
from ..population.parties import single_party, starting_mix
from .util import (
    AXES,
    HOUSE_TERM_MONTHS,
    PRESIDENT_TERM_MONTHS,
    clip,
    district_axes,
    dot,
    faction_balance,
    mean_profile,
    next_politician_id,
    party_factions,
    region_name,
)

INTEREST_POOL = (
    ("small business", 0.0, 0.0), ("labor unions", 0.3, -0.3), ("agriculture", -0.6, 0.0), ("teachers", 0.1, -0.1),
    ("health providers", 0.1, 0.1), ("energy producers", -0.4, 0.2), ("veterans", -0.2, 0.2),
    ("retirees", 0.0, 0.5), ("technology firms", 0.5, -0.3), ("manufacturers", -0.1, 0.0),
    ("real estate", 0.3, 0.0), ("civil-liberties groups", 0.4, -0.2),
)
"""(group, urban tilt, senior tilt) used to draw two interest-group pressures per member."""
LEAN_URBAN_TILT = {"R": -0.9, "D": 0.9, "L": 0.3, "I": 0.0}
LEAN_SENIOR_TILT = {"R": 1.2, "D": -1.0, "L": -1.5, "I": 0.0}
CAMPAIGN_FACTOR_DRAWS = 8


DISTRICT_SPREAD = {"single": 0.22, "multi": 0.65}
"""SD of district partisanship (log scale). Multi-party countries need safe and competitive seats; modeling assumption."""


def make_districts(
    seed: int, kind: str, n: int, baseline_lean: dict[str, float], home: str = "R", spread: float = DISTRICT_SPREAD["single"],
) -> list[DistrictProfile]:
    """Same districts in every country (stream carries no country id). Partisan noise goes by role (home party first), so
    the home party is equally strong in the same districts everywhere."""
    roles = [home, *(k for k in ("R", "D", "L", "I") if k != home)]
    rng = rng_for(seed, f"founding.districts.{kind}", 0)
    out: list[DistrictProfile] = []
    for i in range(n):
        region = int(rng.integers(8))
        urban = clip(float(rng.beta(2.2, 2.2)), 0.04, 0.97)
        income = 52_000.0 * float(np.exp(0.22 * rng.standard_normal() + 0.25 * (urban - 0.5)))
        senior = clip(0.20 - 0.06 * (urban - 0.5) + 0.03 * float(rng.standard_normal()), 0.08, 0.34)
        noise = {k: spread * float(rng.standard_normal()) for k in roles}
        logits = {
            k: (float(np.log(baseline_lean[k])) if baseline_lean.get(k, 0.0) > 0 else -np.inf) + LEAN_URBAN_TILT[k] * (urban - 0.5)
            + LEAN_SENIOR_TILT[k] * (senior - 0.2) + noise[k]
            for k in ("R", "D", "L", "I")
        }
        z = {k: float(np.exp(v)) for k, v in logits.items()}
        tot = sum(z.values())
        label = f"House District {i + 1:02d}" if kind == "house" else f"Senate Seat {i + 1:02d}"
        out.append(
            DistrictProfile(
                name=label, region=region, urban_share=round(urban, 3), median_income=round(income, -2),
                senior_share=round(senior, 3), lean={k: round(v / tot, 4) for k, v in z.items()},
            )
        )
    return out


def assign_factions(
    rng: np.random.Generator, factions: list[Faction], districts: list[DistrictProfile]
) -> list[Faction]:
    """One faction per district. Quotas follow `initial_share`; seats go to the best-fitting districts first."""
    n = len(districts)
    shares = np.array([f.initial_share for f in factions], dtype=float)
    shares = shares / shares.sum()
    exact = shares * n
    quota = np.floor(exact).astype(int)
    for j in np.argsort(-(exact - quota), kind="stable")[: n - int(quota.sum())]:
        quota[j] += 1
    axes = [district_axes(d) for d in districts]
    raw = np.array([[dot(f.ideology, a) for f in factions] for a in axes])
    z = (raw - raw.mean(axis=0)) / (raw.std(axis=0) + 0.15) + 0.5 * rng.standard_normal(raw.shape)
    pairs = sorted(((float(z[i, j]), i, j) for i in range(n) for j in range(len(factions))), key=lambda t: (-t[0], t[1], t[2]))
    out: list[Faction | None] = [None] * n
    left = quota.copy()
    for _, i, j in pairs:
        if out[i] is None and left[j] > 0:
            out[i] = factions[j]
            left[j] -= 1
    return [f if f is not None else factions[0] for f in out]


def draw_interests(rng: np.random.Generator, d: DistrictProfile) -> list[str]:
    score = [
        t_u * (d.urban_share - 0.5) * 2 + t_s * (d.senior_share - 0.2) * 5 + float(rng.gumbel())
        for _, t_u, t_s in INTEREST_POOL
    ]
    top = np.argsort(-np.array(score))[:2]
    return [INTEREST_POOL[int(j)][0] for j in top]


def _person(
    ctx: SimContext, c: CountryId, role: str, faction: Faction, district: DistrictProfile, base: dict[str, float],
    senate_class: int | None, term_ends: int, terms_served: int,
) -> Politician:
    """`base` holds the shared draws (name, age, ambition, z, approval, interests)."""
    cs = ctx.country(c)
    ideology = {k: round(clip(faction.ideology[k] + 0.15 * base[f"z_{k}"], -1.0, 1.0), 3) for k in AXES}
    return Politician(
        id=next_politician_id(cs, c), country=c, name=str(base["name"]), role=role,  # type: ignore[arg-type]
        party=faction.party,  # type: ignore[arg-type]
        faction=faction.id, district_profile=district, ideology_vector=ideology, ambition=round(base["ambition"], 2),
        approval=round(base["approval"], 1), age=int(base["age"]),
        bio=f"Age {int(base['age'])}; founding {role.replace('_', ' ')} for {district.name} ({region_name(district.region)}).",
        interests=list(base["interests"]),  # type: ignore[arg-type]
        memory_summary="Founding member of the government.", senate_class=senate_class, term_ends_month=term_ends,
        terms_served=terms_served, loyalty=0.8,
    )


def _draw_person(rng: np.random.Generator, d: DistrictProfile, age_lo: int, age_hi: int, prior_max: int) -> dict[str, object]:
    sex = "male" if rng.random() < 0.5 else "female"
    out: dict[str, object] = {
        "name": make_name(rng, sex), "age": int(rng.integers(age_lo, age_hi + 1)),
        "ambition": float(rng.beta(2.0, 2.0)), "approval": clip(50.0 + 7.0 * float(rng.standard_normal()), 25.0, 75.0),
        "interests": draw_interests(rng, d), "prior": int(rng.integers(0, prior_max + 1)),
    }
    for k in AXES:
        out[f"z_{k}"] = float(rng.standard_normal())
    return out


async def seat_government(ctx: SimContext, c: CountryId) -> None:
    cs = ctx.country(c)
    if cs.politicians:
        return
    static, cfg = ctx.static, ctx.config
    factions = party_factions(static, cs.label_party)
    baseline_lean = starting_mix(static, cfg, c)
    spread = DISTRICT_SPREAD["single" if single_party(cfg) else "multi"]
    house_d = make_districts(cfg.seed, "house", cfg.house_size, baseline_lean, c, spread)
    senate_d = make_districts(cfg.seed, "senate", cfg.senate_size, baseline_lean, c, spread)
    people = rng_for(cfg.seed, "founding.people", 0)
    pick = rng_for(cfg.seed, f"founding.factions.{c}", 0)

    house_f = assign_factions(pick, factions, house_d)
    senate_f = assign_factions(pick, factions, senate_d)
    created: dict[str, Politician] = {}

    def add(p: Politician) -> None:
        cs.politicians[p.id] = p
        created[p.id] = p

    for d, f in zip(house_d, house_f, strict=True):
        base = _draw_person(people, d, 34, 72, 2)
        add(_person(ctx, c, "representative", f, d, base, None, HOUSE_TERM_MONTHS, 1 + int(base["prior"])))  # type: ignore[arg-type]
    for i, (d, f) in enumerate(zip(senate_d, senate_f, strict=True)):
        base = _draw_person(people, d, 40, 74, 1)
        klass = i % 3 + 1
        add(_person(ctx, c, "senator", f, d, base, klass, klass * HOUSE_TERM_MONTHS, 1 + int(base["prior"])))  # type: ignore[arg-type]
    national = mean_profile(house_d, "National")
    weights = np.array([f.initial_share for f in factions], dtype=float)
    weights = weights / weights.sum()
    for role, term in (("president", PRESIDENT_TERM_MONTHS), ("vice_president", PRESIDENT_TERM_MONTHS)):
        base = _draw_person(people, national, 50, 68, 0)
        idx = int(pick.choice(len(factions), p=weights))
        if role == "vice_president" and len(factions) > 1 and factions[idx].id == _president_faction(cs):
            idx = (idx + 1 + int(pick.integers(len(factions) - 1))) % len(factions)
        base["approval"] = 50.0
        add(_person(ctx, c, role, factions[idx], national, base, None, term, 1))  # type: ignore[arg-type]

    president = next(p for p in created.values() if p.role == "president")
    vp = next(p for p in created.values() if p.role == "vice_president")
    cs.institutions.president_id = president.id
    cs.institutions.vice_president_id = vp.id
    cs.factions_balance = faction_balance(cs)
    ctx.emit("politicians.updated", {"politicians": created}, c)
    ctx.emit("institutions.updated", {"institutions": cs.institutions, "factions_balance": cs.factions_balance}, c)
    ctx.emit(
        "headline",
        {"text": f"{cfg.house_size} representatives, {cfg.senate_size} senators and a new president take office in {cs.name}",
         "kind": "government", "ref_id": president.id},
        c,
    )


def _president_faction(cs) -> str | None:  # type: ignore[no-untyped-def]
    for p in cs.politicians.values():
        if p.role == "president":
            return p.faction
    return None
