"""Party membership: home-party citizens, one switching rule for everyone, nothing leaks into the economy."""

import numpy as np
import pytest

from polsim.config import load_static
from polsim.contracts import COUNTRIES, RunConfig
from polsim.contracts.frame import LEANS
from polsim.elections.switching import switch_probability
from polsim.population import parties
from polsim.population.model import Population

S = load_static()
N = 20_000


def _frame(cfg: RunConfig, c: str, pop: Population | None = None):  # type: ignore[no-untyped-def]
    f = (pop or Population(S)).generate(cfg.seed, N)
    parties.assign_starting(f, S, cfg, c)  # type: ignore[arg-type]
    return f


def test_isolated_everyone_belongs_to_the_home_party() -> None:
    cfg = RunConfig(seed=3)
    for c in COUNTRIES:
        assert parties.mix_of(_frame(cfg, c))[c] == 1.0


@pytest.mark.parametrize("kw", [{"world_mode": "connected"}, {"open_mode": True}])
def test_home_majority_is_the_same_size_everywhere(kw: dict) -> None:  # type: ignore[type-arg]
    cfg = RunConfig(seed=3, **kw)
    pop = Population(S)
    frames = {c: _frame(cfg, c, pop) for c in COUNTRIES}
    loyal = {c: frames[c].lean == LEANS.index(c) for c in COUNTRIES}
    assert (loyal["R"] == loyal["D"]).all() and (loyal["R"] == loyal["L"]).all()  # the same households
    assert loyal["R"].mean() == pytest.approx(0.50, abs=0.015)
    for c in COUNTRIES:
        for other in set(COUNTRIES) - {c}:
            assert parties.mix_of(frames[c])[other] == pytest.approx(0.17, abs=0.015)


def _share_after(home: str, mood: float, months: int = 48) -> dict[str, float]:
    cfg = RunConfig(seed=5, world_mode="connected")
    f = _frame(cfg, home)
    for m in range(1, months + 1):
        parties.switch_voters(f, cfg.seed, m, home, mood, {p: 0.0 for p in parties.PARTIES})
    return parties.mix_of(f)


def test_switching_rule_treats_every_party_alike() -> None:
    for mood in (-0.5, 0.0, 0.8):
        home = [_share_after(c, mood)[c] for c in COUNTRIES]
        assert max(home) - min(home) < 0.015, (mood, home)


def test_dissatisfaction_costs_the_governing_party() -> None:
    good, flat, bad = (_share_after("L", m)["L"] for m in (-0.8, 0.0, 0.8))
    assert good > flat > bad
    assert abs(flat - 0.50) < 0.05  # sticky when nothing is wrong
    assert bad < 0.44


def test_isolated_never_switches() -> None:
    cfg = RunConfig(seed=5)
    from polsim.contracts.world import CountryState

    f = _frame(cfg, "D")
    cs = CountryState(id="D", name="D", label_party="D", levers={}, metrics={})
    assert not parties.monthly(S, cfg, cs, f, f.copy(), 1, 1.0).any()


def test_politicians_rarely_switch_until_their_district_moves() -> None:
    assert switch_probability(0.60, 0.12, 1.2, 0.5) < 0.002
    assert switch_probability(0.25, 0.50, 0.8, 0.5) > 0.02
    assert switch_probability(0.01, 0.95, 0.0, 1.0) <= 0.30


def test_origin_mix_weights_sources() -> None:
    cfg = RunConfig(seed=5, world_mode="connected")
    frames = {c: _frame(cfg, c) for c in COUNTRIES}
    m = parties.origin_mix({"D": 1.0, "W": 1.0}, frames)  # type: ignore[arg-type]
    assert sum(m.values()) == pytest.approx(1.0)
    assert m["D"] > m["R"] and np.isclose(m["D"], (parties.mix_of(frames["D"])["D"] + 0.28) / 2)


def test_arrivals_bring_their_party() -> None:
    from polsim.contracts.world import CountryState

    cfg = RunConfig(seed=5, world_mode="connected")
    f = _frame(cfg, "L")
    cs = CountryState(id="L", name="L", label_party="L", levers={}, metrics={})
    rows = np.arange(0, 4000)
    after = f.copy()
    parties.monthly(S, cfg, cs, f, after, 1, 0.0, rows, {"R": 0.0, "D": 1.0, "L": 0.0, "I": 0.0})
    assert (after.lean[rows] == LEANS.index("D")).mean() > 0.98  # a few may switch the same month
    assert parties.mix_of(after)["D"] > parties.mix_of(f)["D"] + 0.1
