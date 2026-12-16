"""Security events: schedule, exposure, effects and even treatment of the three countries."""

import pytest

from polsim.common.params import ParamSet
from polsim.config import load_static
from polsim.contracts import RunConfig, Shock
from polsim.contracts.interfaces import GovernanceSignals
from polsim.engine import security
from polsim.engine.pipeline import Engine, baseline_lever_numbers, shock_intensity
from polsim.population.model import Population
from polsim.shocks import build_schedule

S = load_static()
P = ParamSet(S.parameters.values(), "none")  # type: ignore[arg-type]
BASE = {**S.baseline_metrics, **baseline_lever_numbers(S.baseline_levers)}
KINDS = {"war": "war", "terrorism": "terrorism", "cyberattack": "cyberattack", "civil_unrest": "unrest"}


def test_off_by_default_and_other_events_do_not_move() -> None:
    assert RunConfig().security_events is False
    for mode in ("isolated", "connected"):
        off, on = build_schedule(7, 20, mode), build_schedule(7, 20, mode, True)
        assert [s for s in on if not s.id.startswith("security-")] == off
        assert {s.type for s in on} - {s.type for s in off} <= set(KINDS)
    assert on == build_schedule(7, 20, "connected", True)


def test_frequencies() -> None:
    n = 400
    count = dict.fromkeys(KINDS, 0)
    for seed in range(n):
        for s in build_schedule(seed, 20, "isolated", True):
            if s.type in KINDS:
                count[s.type] += 1
                assert s.start_month >= 10 and 0.3 <= s.severity <= 1 and set(s.effects) == {KINDS[s.type]}
    for kind, want in (("war", 0.5), ("terrorism", 1.5), ("cyberattack", 2.0), ("civil_unrest", 1.5)):
        assert count[kind] / n == pytest.approx(want, abs=0.1)


@pytest.mark.parametrize("event", list(security.EFFECTS))
def test_exposure_is_one_at_the_start_and_bounded(event: str) -> None:
    levers = S.baseline_levers
    assert security.exposure(event, levers, S.baseline_metrics, BASE, P) == pytest.approx(1.0)
    top = {k: (lv.max if lv.type == "continuous" else v) for k, v in levers.items() for lv in [S.levers[k]]}
    low = {k: (lv.min if lv.type == "continuous" else v) for k, v in levers.items() for lv in [S.levers[k]]}
    bad = {**S.baseline_metrics, "unemployment": 25.0, "poverty_rate": 50.0, "trust_in_government": 3.0}
    for lv, m in ((top, S.baseline_metrics), (low, S.baseline_metrics), (levers, bad)):
        assert P["security.exposure_min"] <= security.exposure(event, lv, m, BASE, P) <= P["security.exposure_max"]  # type: ignore[arg-type]


def test_policies_and_conditions_change_exposure() -> None:
    def x(event: str, levers: dict | None = None, metrics: dict | None = None) -> float:
        return security.exposure(event, {**S.baseline_levers, **(levers or {})}, {**S.baseline_metrics, **(metrics or {})}, BASE, P)

    assert x("war", {"spend_defense": 6.0}) < 1 < x("war", {"spend_defense": 1.0})
    assert x("terrorism", {"crime_police_spending": 1.2}) < 1 < x("terrorism", {"crime_police_spending": 0.3})
    assert x("cyberattack", {"spend_infrastructure": 3.0}) < 1 < x("cyberattack", {"spend_infrastructure": 0.0})
    assert x("unrest", metrics={"unemployment": 10.0}) > 1 > x("unrest", metrics={"poverty_rate": 5.0})


def test_expand_leaves_other_shocks_alone() -> None:
    plain = {"demand": -2.0}
    assert security.expand(plain, S.baseline_levers, S.baseline_metrics, BASE, P) is plain
    out = security.expand({"demand": -2.0, "war": 1.0}, S.baseline_levers, S.baseline_metrics, BASE, P)
    assert "war" not in out and out["demand"] == pytest.approx(-2.0 + P["security.war_demand"])


def _run(events: list[Shock], months: int = 30) -> list[dict[str, float]]:
    engine = Engine(S, Population(S))
    m, lat, frame = engine.init_country(RunConfig(seed=3, households=2000))
    out = []
    for k in range(1, months + 1):
        m, lat, frame = engine.step(m, lat, frame, dict(S.baseline_levers), shock_intensity(events, k), k, 3, GovernanceSignals())
        out.append(m)
    return out


@pytest.mark.parametrize("kind,metric,sign", [
    ("war", "debt_to_gdp", 1), ("war", "inflation", 1), ("terrorism", "output_gap", -1),
    ("cyberattack", "trust_in_government", -1), ("civil_unrest", "violent_crime", 1), ("civil_unrest", "property_crime", 1),
])
def test_each_event_moves_the_engine(kind: str, metric: str, sign: int) -> None:
    ev = Shock(id="x", type=kind, name="x", start_month=10, duration_months=12, severity=1.0, effects={KINDS[kind]: 1.0})  # type: ignore[arg-type]
    quiet, hit = _run([]), _run([ev])
    assert quiet[8] == hit[8]
    assert sign * (hit[15][metric] - quiet[15][metric]) > 0
