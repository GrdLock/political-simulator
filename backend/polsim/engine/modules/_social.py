"""Shared helpers for the social-outcome modules (education, health, crime, environment, freedom, trust, wellbeing).

Everything here is pure. Conventions:
- Effects are written as deltas against the baseline lever value (``dsat``, ``cat_offset``) or against the
  baseline / baseline-trend metric value (``mdev``, ``ldev``, ``trend_dev``), so the baseline is exactly neutral.
- ``sat(x, s) = s * tanh(x / s)`` has unit slope at zero and saturates at +-s: diminishing returns.
- Levels move toward targets by partial adjustment ``x += (target - x) * (1 - exp(-1 / (12 * tau)))``.
"""

import math
from functools import lru_cache

from ...config import load_static
from ...contracts.common import LeverValue
from ...contracts.interfaces import ModuleContext


@lru_cache(maxsize=1)
def _static():
    return load_static()


def lever_base(lever_id: str) -> LeverValue:
    return _static().levers[lever_id].baseline_value


def base_num(lever_id: str) -> float:
    v = lever_base(lever_id)
    if isinstance(v, str):
        raise TypeError(f"{lever_id} is categorical")
    return float(v)


def sat(x: float, s: float) -> float:
    return s * math.tanh(x / s)


def dsat(ctx: ModuleContext, lever_id: str, scale: float) -> float:
    """Saturating response to a numeric lever, zero at the baseline lever value."""
    return sat(ctx.num(lever_id), scale) - sat(base_num(lever_id), scale)


def dlin(ctx: ModuleContext, lever_id: str) -> float:
    return ctx.num(lever_id) - base_num(lever_id)


def dlog(ctx: ModuleContext, lever_id: str) -> float:
    """ln(lever / baseline lever), with a floor so a lever at zero stays finite."""
    return math.log(max(ctx.num(lever_id), 1e-3) / max(base_num(lever_id), 1e-3))


def cat_offset(ctx: ModuleContext, lever_id: str, prefix: str, module: str) -> float:
    """Offset of a categorical lever relative to its baseline value. Parameter ``<module>.<prefix>_<value>``;
    the baseline value itself is zero by definition and has no parameter."""
    base = str(lever_base(lever_id))
    cur = ctx.cat(lever_id)
    if cur == base:
        return 0.0
    return ctx.params[f"{module}.{prefix}_{cur}"]


def metric(ctx: ModuleContext, key: str) -> float:
    return ctx.prev.get(key, ctx.baseline[key])


def mdev(ctx: ModuleContext, key: str) -> float:
    """Metric minus its baseline value."""
    return metric(ctx, key) - ctx.baseline[key]


def ldev(ctx: ModuleContext, key: str) -> float:
    """ln(metric / baseline)."""
    return math.log(max(metric(ctx, key), 1e-6) / max(ctx.baseline[key], 1e-6))


def trend_ref(ctx: ModuleContext, key: str, growth: float, month: float | None = None) -> float:
    m = ctx.month if month is None else month
    return ctx.baseline[key] * math.exp(growth * m / 12.0)


def trend_dev(ctx: ModuleContext, key: str, growth: float) -> float:
    """ln(metric / (baseline * growth path)): zero when a level metric follows the baseline growth path."""
    return math.log(max(metric(ctx, key), 1e-6) / trend_ref(ctx, key, growth))


def relax(x: float, target: float, tau_years: float) -> float:
    return x + (target - x) * (1.0 - math.exp(-1.0 / (12.0 * tau_years)))


def clamp_metric(metric_id: str, v: float) -> float:
    m = _static().metrics[metric_id]
    if math.isnan(v):
        return float(ctx_nan_fallback(metric_id))
    return min(max(v, m.plausible_min), m.plausible_max)


def ctx_nan_fallback(metric_id: str) -> float:
    return _static().baseline_metrics[metric_id]


def concave01(x: float) -> float:
    """Increasing, concave map of [0, 1] onto [0, 1] (steep at 0, flat at 1)."""
    x = min(max(x, 0.0), 1.0)
    return 1.0 - (1.0 - x) ** 2
