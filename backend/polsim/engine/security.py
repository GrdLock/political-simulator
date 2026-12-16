"""Security events: war, terrorism, cyberattack and civil unrest.

The schedule gives every country the same event, month and severity. The schedule writes one channel per event
(`war`, `terrorism`, `cyberattack`, `unrest`, each severity x envelope). `expand` turns those into the ordinary engine
channels, multiplied by the country's exposure. Exposure is 1 at the shared starting point and stays between
`exposure_min` and `exposure_max`; it depends only on policy settings and outcomes, never on country or party:

- war: defense spending lowers it, with diminishing returns.
- terrorism: police spending lowers it, with diminishing returns.
- cyberattack: infrastructure and research spending lower it.
- unrest: unemployment, poverty, inequality and low trust raise it.

Nothing is free: each kind of spending has its usual cost in the budget."""

import math
from collections.abc import Mapping

from ..contracts.common import LeverValue
from ..contracts.interfaces import ParamLookup

EFFECTS: dict[str, tuple[str, ...]] = {
    "war": ("demand", "capital_destruction", "mortality", "inflation", "trust", "emergency_spending"),
    "terrorism": ("demand", "capital_destruction", "mortality", "unemployment", "emergency_spending"),
    "cyberattack": ("demand", "tfp", "credit", "trust", "emergency_spending"),
    "unrest": ("demand", "capital_destruction", "crime", "trust", "emergency_spending"),
}
"""Event channel -> engine channels. The size at severity 1 is the parameter `security.<event>_<channel>`."""


def exposure(
    event: str, levers: Mapping[str, LeverValue], metrics: Mapping[str, float], baseline: Mapping[str, float],
    p: ParamLookup,
) -> float:
    def ratio(lever: str) -> float:
        return math.log(max(float(levers[lever]), 0.05) / max(baseline[f"lever.{lever}"], 0.05))  # type: ignore[arg-type]

    def dev(metric: str) -> float:
        return metrics[metric] - baseline[metric]

    if event == "war":
        x = math.exp(-p["security.war_defense"] * ratio("spend_defense"))
    elif event == "terrorism":
        x = math.exp(-p["security.terrorism_police"] * ratio("crime_police_spending"))
    elif event == "cyberattack":
        spend = sum(float(levers[k]) - baseline[f"lever.{k}"] for k in ("spend_infrastructure", "spend_rnd"))  # type: ignore[arg-type]
        x = math.exp(-p["security.cyberattack_investment"] * spend)
    else:
        x = math.exp(
            p["security.unrest_unemployment"] * dev("unemployment") + p["security.unrest_poverty"] * dev("poverty_rate")
            + p["security.unrest_gini"] * dev("gini") - p["security.unrest_trust_level"] * dev("trust_in_government")
        )
    return min(max(x, p["security.exposure_min"]), p["security.exposure_max"])


def expand(
    shocks: dict[str, float], levers: Mapping[str, LeverValue], metrics: Mapping[str, float],
    baseline: Mapping[str, float], p: ParamLookup,
) -> dict[str, float]:
    """Replace security channels by ordinary channels. Returns the input unchanged when no such event is active."""
    active = [e for e in EFFECTS if shocks.get(e)]
    if not active:
        return shocks
    out = {k: v for k, v in shocks.items() if k not in EFFECTS}
    for e in active:
        size = shocks[e] * exposure(e, levers, metrics, baseline, p)
        for ch in EFFECTS[e]:
            out[ch] = out.get(ch, 0.0) + size * p[f"security.{e}_{ch}"]
    return out
