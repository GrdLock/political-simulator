import asyncio

import pytest
from test_core_support import (
    FakeClock,
    ScriptGov,
    comparable_events,
    fake_config,
    fake_deps,
    make_static,
)

from polsim.clock.pacing import Pacer
from polsim.clock.simulation import Simulation
from polsim.contracts.common import COUNTRIES
from polsim.contracts.interfaces import HoldRun
from polsim.state.store import RunStore

STATIC = make_static()


async def run_full(tmp_path, run_id, years=1, **kw):
    sim = await Simulation.create(
        fake_config(years), run_id=run_id, runs_dir=tmp_path, static=STATIC, deps=fake_deps(STATIC, **kw)
    )
    await sim.run_to_end()
    return sim


async def reference(tmp_path, years=1):
    sim = await run_full(tmp_path, "ref", years)
    events = sim.store.events(0, 100000)
    metrics = sim.store.metric_rows()
    countries = sim.world.model_dump(mode="json")["countries"]
    assert sim.state == "finished"
    await sim.close()
    return events, metrics, countries


async def test_scripted_governance_enacts_laws(tmp_path):
    sim = await run_full(tmp_path, "g", years=2)
    for c in COUNTRIES:
        cs = sim.world.countries[c]
        assert cs.laws, "scripted governance should enact catalog bills"
        for law in cs.laws.values():
            assert law.lever_changes and law.effective_month > law.enacted_month
    assert sim.world.countries["R"].laws != sim.world.countries["D"].laws
    await sim.close()


@pytest.mark.parametrize("restart", [False, True])
async def test_pause_resume_restart_equals_uninterrupted(tmp_path, restart):
    ref_events, ref_metrics, ref_world = await reference(tmp_path / "a")
    sim = await Simulation.create(
        fake_config(), run_id="x", runs_dir=tmp_path / "b", static=STATIC, deps=fake_deps(STATIC)
    )
    sim.listeners.append(lambda evs: sim.request_pause() if any(e.type == "clock.month" and e.month == 5 for e in evs) else None)
    await sim.resume()
    await sim.wait_idle()
    assert sim.state == "paused" and sim.world.month == 5
    if restart:
        await sim.close()
        sim = await Simulation.load("x", runs_dir=tmp_path / "b", static=STATIC, deps=fake_deps(STATIC))
        assert sim.state == "paused" and sim.world.month == 5
    sim.listeners.clear()
    await sim.run_to_end()
    assert sim.state == "finished"
    events = sim.store.events(0, 100000)
    assert comparable_events(events) == comparable_events(ref_events)
    assert [e.id for e in events] == list(range(1, len(events) + 1))
    assert sim.store.metric_rows() == ref_metrics
    assert sim.world.model_dump(mode="json")["countries"] == ref_world
    await sim.close()


async def test_crash_recovery_truncates_after_snapshot(tmp_path):
    ref_events, ref_metrics, _ = await reference(tmp_path / "a")
    gate = asyncio.Event()

    async def block(ctx):
        if ctx.month == 8:
            await gate.wait()

    sim = await Simulation.create(
        fake_config(), run_id="x", runs_dir=tmp_path / "b", static=STATIC,
        deps=fake_deps(STATIC, governance=ScriptGov(block)),
    )
    await sim.resume()
    for _ in range(200):
        await asyncio.sleep(0.01)
        if sim.committed_month == 7:
            break
    assert sim.committed_month == 7
    assert sim.store.events(0, 10**6)[-1].month == 7
    # "crash": drop the process state without a pause snapshot
    sim._task.cancel()  # type: ignore[union-attr]
    sim.store.close()
    store = RunStore(tmp_path / "b" / "x" / "run.sqlite")
    # simulate a half-lost tail: garbage event beyond the snapshot must be dropped too
    snap = store.latest_snapshot()
    assert snap is not None and snap.month == 6
    store.close()
    sim2 = await Simulation.load("x", runs_dir=tmp_path / "b", static=STATIC, deps=fake_deps(STATIC))
    assert sim2.world.month == 6
    evs = sim2.store.events(0, 10**6)
    assert evs[-1].id == snap.last_event_id and evs[-1].month == 6
    assert max(m for m, _, _ in sim2.store.metric_rows()) == 6
    await sim2.run_to_end()
    assert comparable_events(sim2.store.events(0, 10**6)) == comparable_events(ref_events)
    assert sim2.store.metric_rows() == ref_metrics
    await sim2.close()


async def test_hold_run_rolls_back_and_retries(tmp_path):
    ref_events, ref_metrics, _ = await reference(tmp_path / "a")
    attempts = {"n": 0}

    async def hold_once(ctx):
        if ctx.month == 5:
            attempts["n"] += 1
            ctx.emit("headline", {"text": "transient", "kind": "x"})
            if attempts["n"] == 1:
                ctx.country("R").metrics["gdp_per_capita"] = -1.0  # uncommitted mutation must vanish
                raise HoldRun("budget cap")

    sim = await Simulation.create(
        fake_config(), run_id="x", runs_dir=tmp_path / "b", static=STATIC,
        deps=fake_deps(STATIC, governance=ScriptGov(hold_once)),
    )
    await sim.resume()
    await sim.wait_idle()
    assert sim.state == "holding" and sim.hold_reason == "budget cap"
    assert sim.world.month == 4 and sim.status().month == 4
    assert sim.world.countries["R"].metrics["gdp_per_capita"] > 0
    stored = sim.store.events(0, 10**6)
    assert max(e.month for e in stored) == 4
    assert not any(e.payload.get("text") == "transient" for e in stored)
    await sim.resume()
    await sim.wait_idle()
    assert sim.state == "finished"
    stored = sim.store.events(0, 10**6)
    assert [e.id for e in stored] == list(range(1, len(stored) + 1))
    assert sum(1 for e in stored if e.payload.get("text") == "transient") == 1
    assert sim.store.metric_rows() == ref_metrics
    await sim.close()


async def test_error_state_is_resumable(tmp_path):
    attempts = {"n": 0}

    async def boom(ctx):
        if ctx.month == 3:
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise ValueError("kaboom")

    sim = await Simulation.create(
        fake_config(), run_id="x", runs_dir=tmp_path, static=STATIC, deps=fake_deps(STATIC, governance=ScriptGov(boom))
    )
    await sim.resume()
    await sim.wait_idle()
    assert sim.state == "error" and "kaboom" in sim.hold_reason and sim.world.month == 2
    assert any(e.type == "run.error" and "kaboom" in e.payload["message"] for e in sim.store.events(0, 10**6))
    await sim.run_to_end()
    assert sim.state == "finished" and sim.world.month == 12
    await sim.close()


async def test_countries_share_schedule_baseline_and_frames(tmp_path):
    deps = fake_deps(STATIC)
    sim = await Simulation.create(fake_config(), run_id="x", runs_dir=tmp_path, static=STATIC, deps=deps)
    w = sim.world
    base = {c: w.countries[c].metrics for c in COUNTRIES}
    assert base["R"] == base["D"] == base["L"]
    assert w.countries["R"].levers == w.countries["L"].levers
    for c in COUNTRIES:  # isolated: everyone belongs to the governing party; everything else is identical
        assert set(sim.frames[c].lean.tolist()) == {COUNTRIES.index(c)}
    blank = {c: sim.frames[c].copy() for c in COUNTRIES}
    for f in blank.values():
        f.lean[:] = 0
    raw = {c: blank[c].to_bytes() for c in COUNTRIES}
    assert raw["R"] == raw["D"] == raw["L"]
    assert w.shock_schedule and len(w.shock_schedule) == 1
    await sim.run_to_end()
    calls = deps.engine.step_calls
    assert len(calls) == 36
    for i in range(0, 36, 3):  # every country got the same shocks in the same month
        assert calls[i] == calls[i + 1] == calls[i + 2]
    assert [e for e in sim.store.events(0, 10**6) if e.type == "shock.started"][0].country is None
    await sim.close()


def test_pacer_accumulates_and_recovers():
    p = Pacer()
    assert p.settle(4, 6) == 2
    assert p.settle(9, 6) == 0 and p.behind == 3
    assert p.settle(4, 6) == 0 and p.behind == 1
    assert p.settle(4, 6) == 1 and p.behind == 0
    assert p.settle(1, 0) == 0


async def test_pacing_with_fake_clock(tmp_path):
    clock = FakeClock()
    work = [4, 9, 4, 4] + [6] * 8

    async def slow(ctx):
        clock.t += work[ctx.month - 1]

    sim = await Simulation.create(
        fake_config(minutes_per_year=1.2), run_id="x", runs_dir=tmp_path, static=STATIC,
        deps=fake_deps(STATIC, governance=ScriptGov(slow), clock=clock),
    )
    await sim.run_to_end()
    assert clock.sleeps == [2.0, 1.0]
    assert sim.pacer.behind == 0
    assert sim.world.month == 12
    await sim.close()


async def test_speed_change_live_and_zero_never_sleeps(tmp_path):
    clock = FakeClock()
    sim = await Simulation.create(
        fake_config(), run_id="x", runs_dir=tmp_path, static=STATIC, deps=fake_deps(STATIC, clock=clock)
    )
    sim.set_minutes_per_year(0)
    await sim.run_to_end()
    assert clock.sleeps == []
    await sim.close()


async def test_waiting_on_labels(tmp_path):
    from polsim.clock.activity import active_labels, activity

    seen = []

    async def watch(ctx):
        async with activity("Country D: floor vote"):
            seen.append(sim.status().waiting_on)

    sim = await Simulation.create(
        fake_config(), run_id="x", runs_dir=tmp_path, static=STATIC, deps=fake_deps(STATIC, governance=ScriptGov(watch))
    )
    await sim.run_to_end()
    assert ["Country D: floor vote"] in seen
    assert active_labels() == []
    await sim.close()
