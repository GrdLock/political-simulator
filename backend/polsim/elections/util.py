"""Helpers shared by founding, elections and term handling."""

import math
import re
from collections.abc import Iterable

import numpy as np

from ..config import StaticData
from ..contracts.common import CountryId
from ..contracts.institutions import ElectionResult
from ..contracts.metrics import Faction
from ..contracts.people import DistrictProfile, Politician
from ..contracts.world import CountryState

AXES = ("market", "austerity", "tradition", "authority", "green")
HOUSE_TERM_MONTHS = 24
SENATE_TERM_MONTHS = 72
PRESIDENT_TERM_MONTHS = 48
MID_INCOME = 52_000.0
"""Median income used to scale district income (baseline.yaml median_income)."""

PRESIDENT_SEAT = "President"
VICE_PRESIDENT_SEAT = "Vice President"


def clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def party_factions(static: StaticData, party: str) -> list[Faction]:
    return sorted((f for f in static.factions.values() if f.party == party), key=lambda f: f.id)


def next_politician_id(cs: CountryState, country: CountryId) -> str:
    """Highest numeric suffix + 1, so ids stay unique after former members are pruned."""
    top = 0
    for pid in cs.politicians:
        m = re.search(r"(\d+)$", pid)
        if m:
            top = max(top, int(m.group(1)))
    return f"{country}-pol-{top + 1:04d}"


def faction_balance(cs: CountryState) -> dict[str, int]:
    out: dict[str, int] = {}
    for p in cs.politicians.values():
        if p.role in ("representative", "senator"):
            out[p.faction] = out.get(p.faction, 0) + 1
    return dict(sorted(out.items()))


def members(cs: CountryState, role: str) -> list[Politician]:
    return sorted((p for p in cs.politicians.values() if p.role == role), key=lambda p: p.id)


def district_axes(d: DistrictProfile) -> dict[str, float]:
    """Direction a district leans on each ideology axis, from its profile (modeling assumption: rural, older and
    lower-income districts lean toward tradition; wealthier ones toward market-oriented policy; urban toward
    environmental priority)."""
    trad = clip(1.6 * (0.5 - d.urban_share) + 2.0 * (d.senior_share - 0.2), -1.0, 1.0) * 0.8
    market = clip(1.2 * (d.median_income / MID_INCOME - 1.0), -1.0, 1.0) * 0.6
    return {
        "market": market, "austerity": 0.3 * market, "tradition": trad, "authority": 0.4 * trad,
        "green": clip(2.0 * (d.urban_share - 0.5), -1.0, 1.0) * 0.7,
    }


def dot(a: dict[str, float], b: dict[str, float]) -> float:
    return sum(a.get(k, 0.0) * b.get(k, 0.0) for k in AXES)


def softmax(u: Iterable[float]) -> list[float]:
    arr = np.array(list(u), dtype=float)
    arr = arr - arr.max()
    e = np.exp(arr)
    return [float(x) for x in e / e.sum()]


def region_name(index: int) -> str:
    try:
        from ..population.generation import REGION_NAMES

        return REGION_NAMES[index % len(REGION_NAMES)]
    except Exception:  # noqa: BLE001
        return f"Region {index}"


def urban_bucket(urban_share: float) -> str:
    return "rural" if urban_share < 0.34 else "suburban" if urban_share < 0.67 else "urban"


def mean_profile(profiles: list[DistrictProfile], name: str) -> DistrictProfile:
    n = max(len(profiles), 1)
    lean = {k: sum(p.lean.get(k, 0.0) for p in profiles) / n for k in ("R", "D", "L", "I")}
    tot = sum(lean.values()) or 1.0
    return DistrictProfile(
        name=name, region=0, urban_share=sum(p.urban_share for p in profiles) / n,
        median_income=sum(p.median_income for p in profiles) / n,
        senior_share=sum(p.senior_share for p in profiles) / n, lean={k: v / tot for k, v in lean.items()},
    )


def pending_results(cs: CountryState, month: int) -> list[ElectionResult]:
    """General-phase results from the most recent November, not yet sworn in (term start is month + 2)."""
    return [e for e in cs.elections if e.phase == "general" and e.month == month - 2]


def safe_log(x: float) -> float:
    return math.log(max(x, 1e-6))
