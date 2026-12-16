import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient
from test_core_support import fake_deps, make_static

from polsim.api.app import create_app
from polsim.contracts.api import AttributionPayload, EventsPage, RunSummary, SeriesPayload
from polsim.contracts.events import RunStatus
from polsim.contracts.legislation import LeverChange
from polsim.governance.compile import compile_catalog_changes

STATIC = make_static()
CONFIG = {
    "seed": 7, "years": 1, "minutes_per_year": 0, "governance": "scripted", "llm_profile": "mock",
    "personas_per_country": 3,
}


def build(tmp_path):
    holder = {}

    def factory(config):
        holder["deps"] = fake_deps(STATIC)
        return holder["deps"]

    return create_app(runs_dir=tmp_path, static=STATIC, deps_factory=factory), holder


async def wait_state(client, state, timeout=20.0):
    for _ in range(int(timeout / 0.05)):
        st = RunStatus.model_validate((await client.get("/api/state")).json()["status"])
        if st.state == state:
            return st
        await asyncio.sleep(0.05)
    raise AssertionError(f"never reached {state}")


async def test_rest_smoke(tmp_path):
    app, holder = build(tmp_path)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
        assert (await c.get("/api/health")).json()["status"] == "ok"
        meta = (await c.get("/api/meta")).json()
        assert [x["id"] for x in meta["countries"]] == ["R", "D", "L"]
        assert (await c.get("/api/catalog")).status_code == 200
        assert isinstance(( await c.get("/api/parameters")).json(), list)
        assert "markdown" in (await c.get("/api/docs/constitution")).json()
        idle = (await c.get("/api/state")).json()
        assert idle["world"] is None and idle["status"]["state"] == "idle"
        assert (await c.post("/api/run/pause")).status_code == 409

        r = await c.post("/api/run/start", json=CONFIG)
        assert r.status_code == 200
        run_id = RunStatus.model_validate(r.json()).run_id
        assert run_id
        st = await wait_state(c, "finished")
        assert st.month == 12
        state = (await c.get("/api/state")).json()
        assert state["world"]["month"] == 12 and state["world"]["run_id"] == run_id

        series = SeriesPayload.model_validate((await c.get("/api/series", params={"metrics": "gdp_per_capita"})).json())
        assert series.months == list(range(13))
        assert list(series.series["R"]) == ["gdp_per_capita"] and len(series.series["D"]["gdp_per_capita"]) == 13

        page = EventsPage.model_validate((await c.get(f"/api/runs/{run_id}/events", params={"limit": 5})).json())
        assert len(page.events) == 5 and page.next_after == page.events[-1].id
        rest = EventsPage.model_validate(
            (await c.get(f"/api/runs/{run_id}/events", params={"after": 10**6})).json()
        )
        assert rest.events == [] and rest.next_after is None

        runs = [RunSummary.model_validate(x) for x in (await c.get("/api/runs")).json()]
        assert runs[0].run_id == run_id and runs[0].state == "finished" and runs[0].month == 12
        assert set(runs[0].overall) == {"R", "D", "L"}

        # attribution is computed once per (law, 12-month bucket)
        laws = state["world"]["countries"]["R"]["laws"]
        law_id = next(iter(laws))
        calls0 = holder["deps"].engine.cf_calls
        a = AttributionPayload.model_validate((await c.get(f"/api/laws/{law_id}/attribution")).json())
        assert a.country == "R" and a.through_month == 12 and a.points
        assert {p.metric for p in a.points} >= {"gdp_per_capita", "unemployment", "emissions"}
        assert holder["deps"].engine.cf_calls == calls0 + 2
        await c.get(f"/api/laws/{law_id}/attribution")
        assert holder["deps"].engine.cf_calls == calls0 + 2
        assert (await c.get("/api/laws/nope/attribution")).status_code == 404

        # a finished run cannot switch profile; speed can change any time
        assert (await c.post("/api/run/profile", json={"llm_profile": "local"})).status_code == 409
        assert (await c.post("/api/run/speed", json={"minutes_per_year": 3})).json()["minutes_per_year"] == 3

        # load another time restores state; delete removes the files
        loaded = (await c.post(f"/api/runs/{run_id}/load")).json()
        assert loaded["world"]["month"] == 12
        assert (await c.delete(f"/api/runs/{run_id}")).json() == {"ok": True}
        assert (await c.get("/api/runs")).json() == []
    await app.state.manager.shutdown()


async def test_run_id_validation_blocks_traversal(tmp_path):
    app, _ = build(tmp_path)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
        for bad in ["..", "..%2F..%2Fetc", "a.b", "%2e%2e", "a%5Cb"]:
            assert (await c.delete(f"/api/runs/{bad}")).status_code in (400, 404, 405)
            assert (await c.post(f"/api/runs/{bad}/load")).status_code in (400, 404)
            assert (await c.get(f"/api/runs/{bad}/events")).status_code in (400, 404)
        assert (await c.delete("/api/runs/does-not-exist")).status_code == 404
    assert tmp_path.exists()


async def test_pause_resume_over_http(tmp_path):
    app, _ = build(tmp_path)
    cfg = dict(CONFIG, years=2, minutes_per_year=0.2)  # 0.5 s per month
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
        await c.post("/api/run/start", json=cfg)
        assert (await c.post("/api/run/start", json=cfg)).status_code == 409
        await asyncio.sleep(0.3)
        st = RunStatus.model_validate((await c.post("/api/run/pause")).json())
        st = await wait_state(c, "paused")
        month = st.month
        assert 1 <= month < 24
        await asyncio.sleep(0.6)
        assert RunStatus.model_validate((await c.get("/api/state")).json()["status"]).month == month
        assert (await c.post("/api/run/save")).status_code == 200
        r = await c.post("/api/run/profile", json={"llm_profile": "local"})
        assert r.json()["state"] == "paused"
        await c.post("/api/run/speed", json={"minutes_per_year": 0})
        await c.post("/api/run/resume")
        st = await wait_state(c, "finished")
        assert st.month == 24
    await app.state.manager.shutdown()


def test_websocket_stream(tmp_path):
    app, _ = build(tmp_path)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            hello = ws.receive_json()
            assert hello["kind"] == "hello" and hello["delta"]["status"]["state"] == "idle"
            assert client.post("/api/run/start", json=CONFIG).status_code == 200
            ids: list[int] = []
            kinds = set()
            for _ in range(400):
                msg = ws.receive_json()
                kinds.add(msg["kind"])
                if msg["kind"] == "events":
                    ids += [e["id"] for e in msg["events"]]
                    if any(e["type"] == "run.finished" for e in msg["events"]):
                        break
            assert "events" in kinds
            assert ids == sorted(ids) and len(set(ids)) == len(ids)
            world = client.get("/api/state").json()["world"]
            assert ids[-1] >= world["last_event_id"] - 1
        assert client.get("/api/health").json()["status"] == "ok"


def test_bad_host_rejected(tmp_path):
    app, _ = build(tmp_path)
    with TestClient(app, base_url="http://evil.example") as client:
        assert client.get("/api/health").status_code == 400


def test_compile_catalog_changes_clamps_and_skips_noops():
    cont = [x for x in STATIC.levers.values() if x.type == "continuous"][0]
    assert cont.min is not None and cont.max is not None
    entry = STATIC.catalog["test-1"]  # an 'add' entry
    cur = dict(STATIC.baseline_levers)
    cur[cont.id] = cont.max
    ch = compile_catalog_changes(STATIC.catalog["test-0"], cur, STATIC)
    assert isinstance(ch[0], LeverChange) and ch[0].from_value == cont.max
    assert ch[0].to_value == pytest.approx(cont.min + (cont.max - cont.min) * 0.3)
    # add beyond the bound clamps; a no-op returns []
    lever2 = entry.lever_changes[0].lever_id
    lv = STATIC.levers[lever2]
    cur2 = dict(STATIC.baseline_levers)
    cur2[lever2] = lv.max
    assert compile_catalog_changes(entry, cur2, STATIC) == []


async def test_headless_batch_and_report(tmp_path):
    """Drives the batch/report code path with fakes (the process pool needs real components)."""
    from test_core_support import fake_config

    from polsim.clock import headless
    from polsim.clock.report import render_report
    from polsim.clock.simulation import Simulation

    results = []
    for seed in (1, 2, 3):
        sim = await Simulation.create(
            fake_config(seed=seed), run_id=f"seed-{seed}", runs_dir=tmp_path, static=STATIC, deps=fake_deps(STATIC)
        )
        await sim.run_to_end()
        # same shape as headless._run builds
        from polsim.clock.scores import category_scores, overall

        out = {"seed": seed, "run_id": sim.run_id, "state": sim.state, "error": "", "countries": {}}
        rows = sim.store.metric_rows()
        for c in ("R", "D", "L"):
            final = sim.world.countries[c].metrics
            out["countries"][c] = {
                "overall": {p: overall(STATIC, final, p) for p in STATIC.presets},
                "categories": category_scores(STATIC, final),
                "metrics": {k: final[k] for k in headless.KEY_METRICS if k in final},
                "trajectory": [[m, overall(STATIC, v, "balanced")] for m, cc, v in rows if cc == c and m % 3 == 0],
            }
        results.append(out)
        await sim.close()
    csv_path, html_path = headless.write_outputs(results, tmp_path / "out", STATIC)
    html = html_path.read_text(encoding="utf-8")
    assert "<svg" in html and "http://" not in html.replace("http://www.w3.org", "") and "Country R" in html
    assert csv_path.read_text().splitlines()[0].startswith("seed,country,overall_balanced")
    assert len(csv_path.read_text().splitlines()) == 1 + 9
    assert render_report(headless.load_results(tmp_path / "out"), STATIC) == html
