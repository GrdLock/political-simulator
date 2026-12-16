"""Scoring: every metric is normalised against its baseline, category scores are means of their scored metrics and the
overall score is a preset-weighted sum of category scores.

    score = 100 + 100 * tanh(sign * (value - baseline) / scale)

The baseline scores exactly 100 for every metric, so every category and the overall score are exactly 100 at baseline.
Because category scores are stored with every snapshot, re-weighting a finished run never needs a re-run
(`rescore_series`)."""

import math
from collections.abc import Mapping, Sequence

from ..config import StaticData
from ..contracts.common import CountryId
from ..contracts.metrics import MetricDef
from ..contracts.world import ScoreSnapshot

WEIGHT_TOLERANCE = 1e-6


def normalize(metric_def: MetricDef, value: float, baseline: float) -> float:
    """Score of one metric on 0-200 (open interval): 100 at baseline, above 100 when better, below when worse."""
    sign = 1.0 if metric_def.higher_is_better else -1.0
    return 100.0 + 100.0 * math.tanh(sign * (value - baseline) / metric_def.normalization.scale)


def category_scores(metrics: Mapping[str, float], static: StaticData) -> dict[str, float]:
    """Mean normalised score of the scored metrics in each category (context metrics are never scored). A category
    appears only when at least one of its scored metrics is present in `metrics`."""
    base = static.baseline_metrics
    sums: dict[str, float] = {}
    counts: dict[str, int] = {}
    for mid, d in static.metrics.items():
        if not d.scored or d.category == "context" or mid not in metrics:
            continue
        sums[d.category] = sums.get(d.category, 0.0) + normalize(d, float(metrics[mid]), base[mid])
        counts[d.category] = counts.get(d.category, 0) + 1
    return {c: sums[c] / counts[c] for c in sums}


def check_weights(weights: Mapping[str, float], categories: Sequence[str] | None = None) -> None:
    """Weights must be non-negative, sum to 1 and (when `categories` is given) name only known categories."""
    if any(w < 0 for w in weights.values()):
        raise ValueError("score weights must not be negative")
    total = sum(weights.values())
    if abs(total - 1.0) > WEIGHT_TOLERANCE:
        raise ValueError(f"score weights must sum to 1, got {total:.6f}")
    if categories is not None:
        unknown = sorted(set(weights) - set(categories))
        if unknown:
            raise ValueError(f"unknown score categories: {', '.join(unknown)}")


def overall(category_scores: Mapping[str, float], weights: Mapping[str, float]) -> float:
    """Weighted sum of category scores. Categories without a weight count zero; weights are not renormalised, so a
    weight set that does not sum to 1 is rejected."""
    check_weights(weights)
    return sum(w * category_scores[c] for c, w in weights.items() if c in category_scores)


def snapshot(
    country: CountryId, month: int, metrics: Mapping[str, float], static: StaticData, preset: str = "balanced"
) -> ScoreSnapshot:
    cats = category_scores(metrics, static)
    return ScoreSnapshot(
        month=month, country=country, category_scores=cats, overall=overall(cats, static.presets[preset].weights),
        preset=preset,
    )


def rescore_series(
    series: Sequence[ScoreSnapshot], static: StaticData, weights: Mapping[str, float] | str, preset: str | None = None,
) -> list[ScoreSnapshot]:
    """The same snapshots under other weights (a weight mapping, or the id of a preset), computed from the stored
    category scores, so no simulation is re-run."""
    if isinstance(weights, str):
        preset, weights = weights, static.presets[weights].weights
    check_weights(weights)
    label = preset or "custom"
    return [
        ScoreSnapshot(
            month=s.month, country=s.country, category_scores=dict(s.category_scores),
            overall=overall(s.category_scores, weights), preset=label,
        )
        for s in series
    ]
