"""The shock schedule: one seeded list of exogenous events shared by all three countries.

Event counts over a 20-year run (scaled linearly for other lengths): 2-3 recessions, a pandemic with probability 0.6,
3-5 natural disasters, at most one financial panic (probability 0.6), about one technology boom and 4-7 scandals.
Nothing starts in the first nine months. Randomness comes only from `rng_for(seed, "shocks.schedule")`, which has no
country id, so every country gets the identical schedule.

Peak effects (the engine ramps them up over the first 20% of the duration and fades them out; see
`engine.pipeline.shock_intensity`) are scaled by severity so that severity 1 matches the worst US episode of the kind:

- recession: output gap about -6 points at severity 1 (the 2007-09 recession is the severe case; the 1990-91 and 2001
  recessions were mild, so low severities cover them), unemployment +3 beyond the output-gap effect.
- pandemic: -2.0 years of life expectancy at peak (US 2019 to 2021 fall was about 2.4 years per CDC NCHS), sharp
  demand and employment loss, higher health costs and lower trust.
- natural disaster: capital loss and emergency spending sized to Hurricane Katrina (about 1% of GDP in damage).
- financial panic: credit stress, demand loss and unemployment as in autumn 2008.
- technology boom: a TFP gain of about 3% at peak, in the spirit of the late-1990s productivity speed-up.
- scandal: trust loss; the role slot hit is the same in each country.

The magnitudes are modeling assumptions anchored on these episodes, not estimates. Channel signs follow
data/shock_channels.yaml: trust, mortality and environment are amounts subtracted, so a positive value hurts."""

import math

import numpy as np

from ..common.rng import rng_for
from ..contracts.world import Shock

FIRST_MONTH = 10
"""No shock starts before this month (months 1-9 are the settling-in period)."""
MIN_RECESSION_GAP = 24
"""Months between recession starts."""
SCANDAL_ROLES = ("president", "speaker", "senate_majority_leader", "cabinet")

DISASTERS = ("Major hurricane", "Severe flooding", "Widespread wildfires", "Major earthquake", "Severe drought", "Tornado outbreak")
SCANDALS = ("Ethics inquiry", "Campaign finance inquiry", "Misconduct allegation", "Conflict-of-interest report", "Disclosure dispute")


def _scaled_count(rng: np.random.Generator, base: float, years: int) -> int:
    """`base` events per 20 years, scaled to the run length with stochastic rounding (always one draw)."""
    x = base * years / 20.0
    return int(math.floor(x)) + int(rng.random() < x - math.floor(x))


def _starts(rng: np.random.Generator, k: int, years: int, min_gap: int = 0) -> list[int]:
    """k start months in [FIRST_MONTH, 12 * years), at least min_gap apart when it is feasible."""
    hi = 12 * years
    out: list[int] = []
    for _ in range(k):
        cand = int(rng.integers(FIRST_MONTH, max(hi, FIRST_MONTH + 1)))
        for _try in range(50):
            if all(abs(cand - o) >= min_gap for o in out):
                break
            cand = int(rng.integers(FIRST_MONTH, max(hi, FIRST_MONTH + 1)))
        out.append(cand)
    return out


def _fx(**kw: float) -> dict[str, float]:
    return {k: round(v, 3) for k, v in kw.items() if v != 0.0}


def build_schedule(seed: int, years: int, world_mode: str = "isolated", security: bool = False) -> list[Shock]:
    """The shock schedule for a run: sorted by start month, ids shock-001, shock-002, ...

    In connected mode world events (global slump, energy price spike, foreign conflict, refugee crisis) are added from
    their own rng streams, so the other shocks, and their ids, are exactly those of the isolated schedule. Security
    events (war, terrorism, cyberattack, civil unrest) work the same way and are added in either mode when `security`."""
    rng = rng_for(seed, "shocks.schedule", 0)
    raw: list[Shock] = []

    def add(kind: str, name: str, start: int, duration: int, sev: float, effects: dict[str, float],
            description: str, role: str | None = None) -> None:
        raw.append(Shock(
            id="", type=kind, name=name, start_month=start, duration_months=duration,  # type: ignore[arg-type]
            severity=round(sev, 3), effects=effects, target_role=role, description=description,
        ))

    def when(start: int) -> str:
        return f"year {(start - 1) // 12 + 1}"

    # recessions
    for s in _starts(rng, _scaled_count(rng, 2.5, years), years, MIN_RECESSION_GAP):
        sev, dur = float(rng.uniform(0.25, 1.0)), int(rng.integers(8, 25))
        add("recession", f"Economic downturn, {when(s)}", s, dur, sev,
            _fx(demand=-6.0 * sev, unemployment=3.0 * sev, credit=0.3 * sev, trust=2.0 * sev, inflation=-0.8 * sev),
            "Output falls below potential and unemployment rises.")

    # pandemic
    if rng.random() < min(1.0, 0.6 * years / 20.0):
        s = _starts(rng, 1, years)[0]
        sev, dur = float(rng.uniform(0.3, 1.0)), int(rng.integers(12, 31))
        add("pandemic", f"Respiratory pandemic, {when(s)}", s, dur, sev,
            _fx(mortality=2.0 * sev, demand=-5.0 * sev, unemployment=3.0 * sev, health_cost=6.0 * sev,
                trust=3.0 * sev, emergency_spending=2.5 * sev),
            "A widespread infectious disease raises mortality, strains health care and cuts activity.")

    # natural disasters
    for s in _starts(rng, _scaled_count(rng, float(rng.integers(3, 6)), years), years):
        sev, dur = float(rng.uniform(0.2, 1.0)), int(rng.integers(3, 10))
        kind = DISASTERS[int(rng.integers(0, len(DISASTERS)))]
        add("natural_disaster", f"{kind}, {when(s)}", s, dur, sev,
            _fx(capital_destruction=1.0 * sev, emergency_spending=0.6 * sev, environment=3.0 * sev,
                demand=-0.6 * sev, unemployment=0.4 * sev, inflation=0.3 * sev),
            "A damaging natural event destroys capital and calls for emergency spending.")

    # financial panic
    if rng.random() < min(1.0, 0.6 * years / 20.0):
        s = _starts(rng, 1, years)[0]
        sev, dur = float(rng.uniform(0.4, 1.0)), int(rng.integers(6, 19))
        add("financial_panic", f"Financial panic, {when(s)}", s, dur, sev,
            _fx(credit=0.9 * sev, demand=-3.0 * sev, unemployment=1.5 * sev, trust=4.0 * sev),
            "Credit markets seize up and lending contracts.")

    # technology boom
    u = float(rng.random())
    n_boom = 0 if u < 0.15 else (1 if u < 0.85 else 2)
    for s in _starts(rng, _scaled_count(rng, float(n_boom), years), years):
        sev, dur = float(rng.uniform(0.3, 1.0)), int(rng.integers(36, 73))
        add("tech_boom", f"Technology boom, {when(s)}", s, dur, sev,
            _fx(tfp=3.0 * sev, demand=0.8 * sev),
            "A burst of new technology lifts productivity.")

    # scandals
    for s in _starts(rng, _scaled_count(rng, float(rng.integers(4, 8)), years), years):
        sev, dur = float(rng.uniform(0.3, 1.0)), int(rng.integers(3, 10))
        role = SCANDAL_ROLES[int(rng.integers(0, len(SCANDAL_ROLES)))]
        kind = SCANDALS[int(rng.integers(0, len(SCANDALS)))]
        add("scandal", f"{kind}, {when(s)}", s, dur, sev, _fx(trust=3.0 * sev),
            "An official comes under public scrutiny.", role)

    raw.sort(key=lambda x: (x.start_month, x.type, x.name))
    base = [x.model_copy(update={"id": f"shock-{i:03d}"}) for i, x in enumerate(raw, start=1)]
    extra = _security_events(seed, years) if security else []
    if world_mode == "connected":
        extra += _world_events(seed, years)
    if not extra:
        return base
    return sorted([*base, *extra], key=lambda x: (x.start_month, x.type, x.name, x.id))


WORLD_EVENTS = (
    # kind, label, events per 20 years, duration range (months), min gap
    ("global_slump", "Global slump", 1.5, (8, 25)),
    ("energy_price_spike", "Energy price spike", 1.5, (6, 19)),
    ("foreign_conflict", "Foreign conflict", 1.0, (6, 25)),
    ("refugee_crisis", "Refugee crisis", 1.0, (6, 19)),
)


def _world_events(seed: int, years: int) -> list[Shock]:
    """One shared list; each kind has its own rng stream. Peak effects are channel intensities the same in every country;
    the trade, price and migration transmission happens in engine.external."""
    out: list[Shock] = []
    n = 0
    for kind, label, per20, (dlo, dhi) in WORLD_EVENTS:
        rng = rng_for(seed, f"shocks.world.{kind}", 0)
        for s in _starts(rng, _scaled_count(rng, per20, years), years):
            sev, dur = float(rng.uniform(0.3, 1.0)), int(rng.integers(dlo, dhi))
            if kind == "global_slump":
                fx = _fx(credit=0.3 * sev, trust=1.0 * sev)
                text = "The outside world's demand falls, cutting export orders and credit."
            elif kind == "energy_price_spike":
                fx = _fx(demand=-0.8 * sev)
                text = "World energy and goods prices jump."
            elif kind == "foreign_conflict":
                fx = _fx(emergency_spending=0.4 * sev, trust=0.5 * sev)
                text = "A conflict abroad lifts prices and strains relations."
            else:
                fx = _fx(emergency_spending=0.1 * sev)
                text = "A surge of displaced people leaves the outside world."
            n += 1
            out.append(Shock(
                id=f"world-{n:03d}", type=kind, name=f"{label}, year {(s - 1) // 12 + 1}",  # type: ignore[arg-type]
                start_month=s, duration_months=dur, severity=round(sev, 3), effects=fx, description=text,
            ))
    return out


SECURITY_EVENTS = (
    # kind, channel, label, events per 20 years, duration range (months), description
    ("war", "war", "War", 0.5, (18, 49), "An outside power draws every country into war. Defense spending limits the damage."),
    ("terrorism", "terrorism", "Terrorist attack", 1.5, (4, 13), "A major attack cuts activity and calls for emergency spending."),
    ("cyberattack", "cyberattack", "Cyberattack", 2.0, (2, 8), "An attack on computer systems disrupts payments, power and public services."),
    ("civil_unrest", "unrest", "Civil unrest", 1.5, (3, 13),
     "Protests and riots. The damage is greater where unemployment, poverty, inequality or distrust is high."),
)


def _security_events(seed: int, years: int) -> list[Shock]:
    """One shared list, each kind from its own rng stream. Exposure is worked out per country in engine.security."""
    out: list[Shock] = []
    for kind, channel, label, per20, (dlo, dhi), text in SECURITY_EVENTS:
        rng = rng_for(seed, f"shocks.security.{kind}", 0)
        for s in _starts(rng, _scaled_count(rng, per20, years), years):
            sev, dur = float(rng.uniform(0.3, 1.0)), int(rng.integers(dlo, dhi))
            out.append(Shock(
                id=f"security-{len(out) + 1:03d}", type=kind, name=f"{label}, year {(s - 1) // 12 + 1}",  # type: ignore[arg-type]
                start_month=s, duration_months=dur, severity=round(sev, 3), effects=_fx(**{channel: sev}), description=text,
            ))
    return out
