"""Static data integrity: cross references between levers, metrics, factions, catalog, config."""

import re

import pytest

from polsim.common.levers import effective_levers
from polsim.config import load_static
from polsim.contracts import Law, LeverChange

S = load_static()


def test_levers_and_metrics() -> None:
    for lv in S.levers.values():
        assert lv.validate_value(lv.baseline_value) is None
        if lv.type == "categorical":
            assert set(lv.value_ideology or {}) == set(lv.allowed_values or [])
    assert set(S.baseline["metrics"]) == set(S.metrics)
    for m in S.metrics.values():
        assert m.plausible_min <= S.baseline_metrics[m.id] <= m.plausible_max


def test_presets_and_factions() -> None:
    cats = {m.category for m in S.metrics.values() if m.scored}
    bal = S.presets["balanced"].weights
    for p in S.presets.values():
        assert set(p.weights) == cats and sum(p.weights.values()) == pytest.approx(1)
        if p.id != "balanced":
            assert sum(max(0, w - bal[c]) for c, w in p.weights.items()) == pytest.approx(0.20)
    for party in "RDL":
        assert sum(f.initial_share for f in S.factions.values() if f.party == party) == pytest.approx(1)


def test_catalog_references() -> None:
    tags = set(re.findall(r"`(\w+)`", S.constitution)) - {"backticks"}
    for e in S.catalog.values():
        assert set(e.faction_support) == set(S.factions), e.id
        assert set(e.constitutional_tags) <= tags, e.id
        for ch in e.lever_changes:
            lv = S.levers[ch.lever_id]
            if ch.op == "set":
                assert lv.validate_value(ch.value) is None, e.id
            else:
                assert lv.type == "continuous", e.id
        for fx in e.expected_effects:
            assert fx.metric in S.metrics, (e.id, fx.metric)
            assert fx.source.strip(), e.id


def test_effective_levers_phase_in_and_strike() -> None:
    law = Law(
        id="x", country="R", bill_id="b", title="t", enacted_month=1, effective_month=3,
        lever_changes=[LeverChange(lever_id="minimum_wage", from_value=0.0, to_value=12.0, phase_in_years=1)],
    )
    base = S.baseline_levers
    assert effective_levers(base, [law], 2)["minimum_wage"] == 0
    assert effective_levers(base, [law], 3)["minimum_wage"] == pytest.approx(1)
    assert effective_levers(base, [law], 60)["minimum_wage"] == 12
    assert effective_levers(base, [law.model_copy(update={"ended_month": 30})], 60)["minimum_wage"] == 0
