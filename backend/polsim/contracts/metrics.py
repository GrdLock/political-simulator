from typing import Literal

from pydantic import Field

from .common import Contract, MetricCategory


class Normalization(Contract):
    """score = 100 + 100 * tanh(sign * (value - baseline) / scale); baseline always scores 100, range (0, 200)."""

    method: Literal["tanh"] = "tanh"
    scale: float = Field(gt=0)


class MetricDef(Contract):
    id: str
    name: str
    category: MetricCategory
    unit: str
    higher_is_better: bool
    scored: bool
    """Counts toward its category's score. 'context' metrics never do."""
    normalization: Normalization
    module: str
    """Engine module that owns (writes) the metric."""
    decimals: int = 1
    plausible_min: float
    plausible_max: float
    """Stability tests fail if a run leaves this range."""
    description: str = ""
    connected_only: bool = False
    """Written only in the `connected` world mode. Never scored."""


class ScorePreset(Contract):
    id: str
    name: str
    description: str = ""
    weights: dict[str, float]
    """Category -> weight; sums to 1."""


class Faction(Contract):
    id: str
    party: str
    name: str
    short: str
    description: str
    ideology: dict[str, float]
    initial_share: float
    priorities: list[str]
    color: str
