from collections import Counter

from polsim.config import load_static
from polsim.shocks import build_schedule

STATIC = load_static()
SEEDS = range(120)


def test_deterministic_and_seed_sensitive():
    a, b = build_schedule(42, 20), build_schedule(42, 20)
    assert [s.model_dump() for s in a] == [s.model_dump() for s in b]
    assert [s.model_dump() for s in build_schedule(43, 20)] != [s.model_dump() for s in a]


def test_counts_over_20_years():
    tot: Counter[str] = Counter()
    for seed in SEEDS:
        s = build_schedule(seed, 20)
        c = Counter(x.type for x in s)
        tot.update(c)
        assert 2 <= c["recession"] <= 3
        assert 3 <= c["natural_disaster"] <= 5
        assert c["financial_panic"] <= 1
        assert 4 <= c["scandal"] <= 7
        assert c["pandemic"] <= 1
        assert c["tech_boom"] <= 2
    n = len(SEEDS)
    assert 0.45 < tot["pandemic"] / n < 0.75
    assert 0.45 < tot["financial_panic"] / n < 0.75
    assert 0.85 < tot["tech_boom"] / n < 1.15


def test_timing_and_ids():
    for seed in SEEDS:
        s = build_schedule(seed, 20)
        assert [x.id for x in s] == [f"shock-{i:03d}" for i in range(1, len(s) + 1)]
        assert [x.start_month for x in s] == sorted(x.start_month for x in s)
        assert all(10 <= x.start_month < 240 and x.duration_months >= 1 for x in s)
        rec = sorted(x.start_month for x in s if x.type == "recession")
        assert all(b - a >= 24 for a, b in zip(rec, rec[1:], strict=False))


def test_channels_and_signs():
    for seed in SEEDS:
        for x in build_schedule(seed, 20):
            assert set(x.effects) <= set(STATIC.shock_channels)
            assert 0.0 < x.severity <= 1.0
            if x.type == "recession":
                assert x.effects["demand"] < 0 < x.effects["unemployment"]
                assert x.effects["demand"] >= -6.0
            if x.type == "tech_boom":
                assert x.effects["tfp"] > 0


def test_scandal_roles():
    roles = set()
    for seed in SEEDS:
        for x in build_schedule(seed, 20):
            assert (x.target_role is not None) == (x.type == "scandal")
            if x.target_role:
                roles.add(x.target_role)
    assert roles == {"president", "speaker", "senate_majority_leader", "cabinet"}


def test_names_neutral_and_short_runs():
    banned = ("republican", "democrat", "liberal", "conservative", "libertarian")
    for x in build_schedule(5, 20):
        assert not any(w in (x.name + x.description).lower() for w in banned)
    assert len(build_schedule(5, 1)) <= 8
    assert all(x.start_month >= 10 for x in build_schedule(5, 3))
