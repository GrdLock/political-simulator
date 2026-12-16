import math

import pytest

from polsim.config import load_static
from polsim.contracts.metrics import MetricDef, Normalization
from polsim.scoring import category_scores, check_weights, normalize, overall, rescore_series, snapshot

STATIC = load_static()
CATEGORIES = ["economy", "health", "wellbeing", "safety", "opportunity", "freedom", "sustainability"]


def _def(higher: bool, scale: float = 5.0) -> MetricDef:
    return MetricDef(
        id="x", name="X", category="economy", unit="", higher_is_better=higher, scored=True,
        normalization=Normalization(scale=scale), module="macro", plausible_min=0, plausible_max=100,
    )


def test_baseline_scores_exactly_100_everywhere():
    cats = category_scores(STATIC.baseline_metrics, STATIC)
    assert set(cats) == {"economy", "health", "wellbeing", "safety", "opportunity", "freedom", "sustainability"}
    assert all(v == 100.0 for v in cats.values())
    for preset in STATIC.presets:
        assert snapshot("R", 0, STATIC.baseline_metrics, STATIC, preset).overall == pytest.approx(100.0, abs=1e-9)


def test_inverted_metric_direction():
    up, down = _def(True), _def(False)
    assert normalize(up, 12.0, 10.0) > 100 > normalize(up, 8.0, 10.0)
    assert normalize(down, 12.0, 10.0) < 100 < normalize(down, 8.0, 10.0)
    assert normalize(up, 15.0, 10.0) == pytest.approx(100 + 100 * math.tanh(1.0))
    assert normalize(down, 15.0, 10.0) == pytest.approx(100 - 100 * math.tanh(1.0))
    assert 0 <= normalize(up, -1e3, 10.0) < normalize(up, 1e3, 10.0) <= 200


def test_real_metrics_move_the_right_way():
    m = dict(STATIC.baseline_metrics)
    m["unemployment"] += 3
    m["median_income"] += 5000
    cats = category_scores(m, STATIC)
    assert cats["economy"] != 100.0
    worse = dict(STATIC.baseline_metrics)
    worse["unemployment"] += 3
    better = dict(STATIC.baseline_metrics)
    better["unemployment"] -= 2
    assert category_scores(worse, STATIC)["economy"] < 100 < category_scores(better, STATIC)["economy"]


def test_context_metrics_never_scored():
    m = dict(STATIC.baseline_metrics)
    m["inflation"] += 10
    m["top_decile_share"] += 20
    assert category_scores(m, STATIC) == category_scores(STATIC.baseline_metrics, STATIC)


def test_reweighting_needs_no_rerun():
    series = []
    for month in range(6):
        m = dict(STATIC.baseline_metrics)
        m["unemployment"] += month
        m["violent_crime"] -= 10 * month
        series.append(snapshot("D", month, m, STATIC, "balanced"))
    for preset in STATIC.presets:
        direct = []
        for month in range(6):
            m = dict(STATIC.baseline_metrics)
            m["unemployment"] += month
            m["violent_crime"] -= 10 * month
            direct.append(snapshot("D", month, m, STATIC, preset))
        again = rescore_series(series, STATIC, preset)
        assert [s.overall for s in again] == pytest.approx([s.overall for s in direct])
        assert all(s.preset == preset for s in again)
    custom = rescore_series(series, STATIC, {"economy": 1.0})
    assert [s.overall for s in custom] == pytest.approx([s.category_scores["economy"] for s in series])
    assert all(s.preset == "custom" for s in custom)


def test_weights_validated():
    with pytest.raises(ValueError):
        overall({"economy": 100.0}, {"economy": 0.5})
    with pytest.raises(ValueError):
        check_weights({"economy": 1.2, "health": -0.2})
    with pytest.raises(ValueError):
        check_weights({"nonsense": 1.0}, ["economy"])
    check_weights(STATIC.presets["balanced"].weights, CATEGORIES)
