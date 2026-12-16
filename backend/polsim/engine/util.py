"""Pure numeric helpers shared by the macro-side modules (macro, labor, prices, fiscal) and the pipeline.

Conventions: levels move toward targets by partial adjustment ``x += (target - x) * (1 - exp(-1 / (12 * tau)))``
with tau in years; effects are written relative to the baseline lever value so the baseline is exactly neutral.
Baseline lever values reach modules through ``ctx.baseline["lever.<id>"]`` (the pipeline adds them to the baseline
metric dict; booleans become 0/1, categorical levers are omitted).
"""

import math
from collections.abc import Mapping

from ..contracts.common import LeverValue
from ..contracts.interfaces import ModuleContext

LEVER_PREFIX = "lever."


def alpha(tau_years: float) -> float:
    return 1.0 - math.exp(-1.0 / (12.0 * max(tau_years, 1e-6)))


def adjust(x: float, target: float, tau_years: float) -> float:
    return x + (target - x) * alpha(tau_years)


def sat(x: float, scale: float) -> float:
    """Saturating response: 1 - exp(-x/scale) for x >= 0; zero for x <= 0."""
    return 1.0 - math.exp(-max(x, 0.0) / scale)


def softcap(x: float, cap: float) -> float:
    """Smooth cap: unit slope at 0, saturates at +-cap."""
    return cap * math.tanh(x / cap)


def sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def hump(x: float, x0: float, opt: float, cost: float, span: float = 100.0) -> float:
    """Quadratic hump around ``opt``, zero at the baseline value ``x0``: -cost * ((x-opt)^2 - (x0-opt)^2) / span^2."""
    return -cost * (((x - opt) ** 2) - ((x0 - opt) ** 2)) / span**2


def num(v: LeverValue) -> float:
    if isinstance(v, str):
        raise TypeError("categorical lever has no numeric value")
    return float(v)


def baseline_lever_numbers(levers: Mapping[str, LeverValue]) -> dict[str, float]:
    """Numeric baseline lever values keyed ``lever.<id>`` (categorical levers are skipped)."""
    return {LEVER_PREFIX + k: float(v) for k, v in levers.items() if not isinstance(v, str)}


def bl(ctx_or_baseline: ModuleContext | Mapping[str, float], lever_id: str) -> float:
    base = ctx_or_baseline.baseline if isinstance(ctx_or_baseline, ModuleContext) else ctx_or_baseline
    return base[LEVER_PREFIX + lever_id]


def prev(ctx: ModuleContext, key: str) -> float:
    return ctx.prev.get(key, ctx.baseline[key])


def ring_get(latent: Mapping[str, float], prefix: str, month: int) -> float:
    """Value stored 12 months ago (slot month % 12, before this month overwrites it)."""
    return latent[f"{prefix}{month % 12}"]


def ring_init(prefix: str, value_at: dict[int, float]) -> dict[str, float]:
    return {f"{prefix}{m % 12}": v for m, v in value_at.items()}
