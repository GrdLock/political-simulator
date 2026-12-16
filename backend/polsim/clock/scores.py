"""Adapters so the clock, reports and API score metrics through `scoring.score` (one implementation of D-005)."""

from collections.abc import Mapping
from typing import TYPE_CHECKING

from ..contracts.common import CountryId
from ..contracts.world import ScoreSnapshot
from ..scoring import score

if TYPE_CHECKING:
    from ..config import StaticData


def category_scores(static: "StaticData", metrics: Mapping[str, float]) -> dict[str, float]:
    return score.category_scores(metrics, static)


def overall(static: "StaticData", metrics: Mapping[str, float], preset: str = "balanced") -> float:
    return score.overall(score.category_scores(metrics, static), static.presets[preset].weights)


def snapshot(
    static: "StaticData", country: CountryId, month: int, metrics: Mapping[str, float], preset: str = "balanced"
) -> ScoreSnapshot:
    return score.snapshot(country, month, metrics, static, preset)
