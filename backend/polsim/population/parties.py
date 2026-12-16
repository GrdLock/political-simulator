"""Which party each household belongs to. Lean affects elections, polls and how members vote, never an outcome metric:
the engine does not read it, so every country keeps the same economic starting point.

- isolated (default): everyone in a country belongs to its governing party. Opinions differ by faction.
- connected, or isolated with Open Mode: every country starts with the same-sized home-party majority
  (baseline.yaml `home_majority`). In connected mode people can then switch, and migrants bring their party along.

Switching uses one set of rules and one noise stream for every country and party. All rates are modeling assumptions:
party membership is sticky (roughly 3% of partisans and 12% of independents a year at neutral conditions).
"""

from collections.abc import Mapping

import numpy as np

from ..common.rng import rng_for
from ..config import StaticData
from ..contracts.common import CountryId
from ..contracts.frame import LEANS, UNEMPLOYED, HouseholdFrame
from ..contracts.world import CountryState, RunConfig

PARTIES = ("R", "D", "L")
INDEPENDENT = LEANS.index("I")
PARTISAN_EXIT = 0.03
"""Annual share of party members who leave at neutral conditions."""
INDEPENDENT_JOIN = 0.12
"""Annual share of independents who join a party at neutral conditions."""
TO_INDEPENDENT = 0.65
"""Share of leavers who become independent instead of joining another party."""
OUTSIDE_WORLD_MIX = {"R": 0.28, "D": 0.28, "L": 0.28, "I": 0.16}


def single_party(config: RunConfig) -> bool:
    return config.world_mode == "isolated" and not config.open_mode


def governing_party(cs: CountryState) -> str:
    """The president's party: the one voters credit or blame. Before anyone is in office, the party the country started with."""
    pres = cs.politicians.get(cs.institutions.president_id or "")
    return pres.party if pres else cs.label_party


def starting_mix(static: StaticData, config: RunConfig, country: str) -> dict[str, float]:
    if single_party(config):
        return {k: 1.0 if k == country else 0.0 for k in LEANS}
    m = static.baseline["home_majority"]
    return {k: float(m["home"] if k == country else m["independent"] if k == "I" else m["other"]) for k in LEANS}


def mix_of(frame: HouseholdFrame) -> dict[str, float]:
    n = np.bincount(frame.lean, minlength=len(LEANS)) / max(len(frame), 1)
    return {k: float(n[i]) for i, k in enumerate(LEANS)}


def _draw(u: np.ndarray, mix: Mapping[str, float], order: list[int]) -> np.ndarray:
    """Map uniforms to leans through the cumulative mix, in `order`."""
    p = np.array([mix[LEANS[i]] for i in order], dtype=float)
    cum = np.cumsum(p / p.sum())
    cum[-1] = 1.0
    return np.array(order, dtype=np.int8)[np.searchsorted(cum, u, side="right").clip(0, len(order) - 1)]


def _order(home: str) -> list[int]:
    """Home party first, then independents, then the others, so the same households are loyal in every country."""
    h = LEANS.index(home)
    return [h, INDEPENDENT, *(i for i in range(len(LEANS)) if i not in (h, INDEPENDENT))]


def assign_starting(frame: HouseholdFrame, static: StaticData, config: RunConfig, country: CountryId) -> None:
    u = rng_for(config.seed, "parties.start").random(len(frame))
    frame.lean[:] = _draw(u, starting_mix(static, config, country), _order(country))


def law_fit_by_party(static: StaticData, cs: CountryState, month: int) -> dict[str, float]:
    """-1..1 per party: how well the last 24 months of laws match each party's sourced positions."""
    vals: dict[str, list[float]] = {p: [] for p in PARTIES}
    for law in cs.laws.values():
        bill = cs.bills.get(law.bill_id or "")
        if bill is None or law.status in ("repealed", "struck") or law.enacted_month <= month - 24:
            continue
        for ref in bill.catalog_refs:
            e = static.catalog.get(ref)
            if e is not None:
                s = e.party_support.model_dump()
                for p in PARTIES:
                    vals[p].append(2.0 * float(s[p]) - 1.0)
    return {p: float(np.mean(v)) if v else 0.0 for p, v in vals.items()}


def switch_rates(gov: str, mood: float, fit: Mapping[str, float], mix: Mapping[str, float]) -> tuple[dict[str, float], dict[str, float]]:
    """(annual exit rate per party, appeal per party). mood: -1 satisfied .. +1 dissatisfied with the government."""
    exits = {}
    for p in PARTIES:
        drive = 1.5 * mood - 1.2 * fit[p] if p == gov else -1.0 * mood + 0.8 * fit[p]
        exits[p] = PARTISAN_EXIT * float(np.exp(np.clip(drive, -1.5, 1.8)))
    appeal = {
        p: 0.5 * float(np.log(max(mix[p], 0.02))) + (-1.5 * mood + fit[p] if p == gov else 0.0) for p in PARTIES
    }
    return exits, appeal


def switch_voters(frame: HouseholdFrame, seed: int, month: int, gov: str, mood: float, fit: Mapping[str, float]) -> np.ndarray:
    """Monthly switching, in place. Returns the mask of rows that changed."""
    n = len(frame)
    u = rng_for(seed, "parties.switch", month).random((3, n))
    old = frame.lean.copy()
    exits, appeal = switch_rates(gov, mood, fit, mix_of(frame))
    annual = np.array([exits[k] if k in exits else INDEPENDENT_JOIN for k in LEANS])[old]
    # personal finances: the unemployed blame the party in power and give the others the benefit of the doubt
    jobless = frame.employment == UNEMPLOYED
    annual = annual * np.where(jobless, np.where(old == LEANS.index(gov), 1.8, np.where(old == INDEPENDENT, 1.2, 0.8)), 1.0)
    moving = u[0] < np.clip(annual, 0.0, 0.5) / 12.0
    to_ind = (old != INDEPENDENT) & (u[1] < TO_INDEPENDENT)
    for i in range(len(LEANS)):
        rows = np.flatnonzero(moving & (old == i))
        if len(rows) == 0:
            continue
        w = {p: 0.0 if LEANS[i] == p else float(np.exp(appeal[p])) for p in PARTIES}
        new = _draw(u[2][rows], {**w, "I": 0.0}, [LEANS.index(p) for p in PARTIES])
        frame.lean[rows] = np.where(to_ind[rows], INDEPENDENT, new)
    return frame.lean != old


def monthly(
    static: StaticData, config: RunConfig, cs: CountryState, before: HouseholdFrame, after: HouseholdFrame, month: int,
    mood: float, arrivals: np.ndarray | None = None, origin_mix: Mapping[str, float] | None = None,
) -> np.ndarray:
    """Keep `after.lean` right once the population has stepped. Returns the rows whose occupants changed party."""
    none = np.zeros(len(after), dtype=bool)
    if single_party(config):
        after.lean[:] = LEANS.index(cs.label_party)
        return none
    current = mix_of(before)
    u = rng_for(config.seed, "parties.entrants", month).random(len(after))
    fresh = after.age < before.age  # a newly formed household took over the row: it takes after its surroundings
    after.lean[:] = np.where(fresh, _draw(u, current, _order(cs.label_party)), before.lean)
    if arrivals is not None and len(arrivals) and origin_mix is not None:
        after.lean[arrivals] = _draw(u[arrivals], origin_mix, _order(cs.label_party))
    if config.world_mode != "connected":
        return none
    changed = switch_voters(
        after, config.seed, month, governing_party(cs), mood, law_fit_by_party(static, cs, month)
    )
    if arrivals is not None and len(arrivals):
        changed[arrivals] = False
    return changed & ~fresh


def origin_mix(shares: Mapping[str, float], frames: Mapping[CountryId, HouseholdFrame]) -> dict[str, float]:
    """Party mix of arrivals, given each origin's share of them ('W' is the outside world)."""
    tot = sum(shares.values())
    out = {k: 0.0 for k in LEANS}
    for o, s in shares.items():
        m = OUTSIDE_WORLD_MIX if o == "W" else mix_of(frames[o])  # type: ignore[index]
        for k in LEANS:
            out[k] += m[k] * s / tot
    return out
