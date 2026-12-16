"""The self-contained HTML export of a run."""

import base64
import gzip
import json
import re
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from polsim.api import export
from polsim.api.app import create_app
from polsim.clock.simulation import Simulation
from polsim.config import load_static
from polsim.contracts import RunConfig

PAGE = "<html><head><title>PolSim</title></head><body><div id=root></div><!--polsim-data--></body></html>"


def _blocks(page: str) -> dict[str, Any]:
    found = re.findall(r'<script type="application/octet-stream" data-polsim="([^"]+)">([^<]+)</script>', page)
    return {n: json.loads(gzip.decompress(base64.b64decode(d))) for n, d in found}


async def _make(runs: Path, run_id: str, **cfg: Any) -> Simulation:
    sim = await Simulation.create(
        RunConfig(seed=9, years=1, minutes_per_year=0, llm_profile="mock", personas_per_country=12, **cfg),
        run_id=run_id, runs_dir=runs, static=load_static(),
    )
    await sim.run_to_end()
    return sim


@pytest.mark.parametrize("world_mode", ["isolated", "connected"])
async def test_export_holds_the_whole_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, world_mode: str) -> None:
    monkeypatch.setattr(export, "ensure_template", lambda: PAGE)
    monkeypatch.setattr(export, "EVENTS_PER_PAGE", 200)
    sim = await _make(tmp_path, "x1", world_mode=world_mode, label="A </script><b> & test")
    try:
        out = export.build_export(sim, tmp_path / "a.html", {"methodology": "m"}, lambda p, t: None, workers=1)
        page = out.read_text(encoding="utf-8")
        data = _blocks(page)
        core = data["core"]
        assert "<title>PolSim: A &lt;/script&gt;&lt;b&gt; &amp; test</title>" in page
        assert core["world"] == json.loads(sim.committed_world_json())
        assert core["status"]["state"] == "finished" and core["status"]["world_mode"] == world_mode
        assert core["summary"]["month"] == 12 and len(core["series"]["months"]) == 13

        ids = [e["id"] for i in range(len(core["event_pages"])) for e in data[f"events-{i}"]]
        assert len(core["event_pages"]) > 1 and ids == list(range(ids[0], sim.world.last_event_id + 1))

        laws = {x for c in sim.world.countries.values() for x in c.laws}
        fx = data["attribution"]
        assert laws and set(fx["without"]) == laws
        for c in "RDL":  # the replay behind the law effects reproduces the run itself
            for metric, vals in fx["actual"][c].items():
                assert vals == pytest.approx(core["series"]["series"][c][metric], rel=1e-6)
    finally:
        await sim.close()


async def test_usage_survives_loading_and_profile_switch(tmp_path: Path) -> None:
    sim = await _make(tmp_path, "x2")
    calls = sum(u.calls for u in sim.status().llm.usage)  # type: ignore[union-attr]
    await sim.close()
    again = await Simulation.load("x2", runs_dir=tmp_path, static=load_static())
    assert calls > 0 and sum(u.calls for u in again.status().llm.usage) == calls  # type: ignore[union-attr]
    again.set_profile("local")
    assert sum(u.calls for u in again.status().llm.usage) == calls  # type: ignore[union-attr]
    await again.close()


def test_export_route(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(sim: Simulation, out: Path, docs: dict[str, str], progress: Any, workers: int | None = None) -> Path:
        assert docs["methodology"] and docs["constitution"]
        progress(0.5, "half")
        out.write_text(PAGE, encoding="utf-8")
        return out

    monkeypatch.setattr("polsim.api.manager.build_export", fake)
    with TestClient(create_app(runs_dir=tmp_path, static=load_static())) as client:
        assert client.post("/api/runs/nope/export").status_code == 404
        cfg = {"seed": 3, "years": 1, "minutes_per_year": 0, "llm_profile": "mock", "personas_per_country": 12, "label": "My run"}
        run_id = client.post("/api/run/start", json=cfg).json()["run_id"]
        assert client.post(f"/api/runs/{run_id}/export").status_code == 409  # still running
        assert client.get(f"/api/runs/{run_id}/export/file").status_code == 404
        client.post("/api/run/pause")
        for _ in range(300):
            if client.get("/api/state").json()["status"]["state"] != "running":
                break
            time.sleep(0.1)
        assert client.post(f"/api/runs/{run_id}/export").json()["state"] == "building"
        for _ in range(300):
            st = client.get(f"/api/runs/{run_id}/export").json()
            if st["state"] != "building":
                break
            time.sleep(0.1)
        assert st["state"] == "ready", st
        res = client.get(f"/api/runs/{run_id}/export/file")
        assert res.status_code == 200 and "polsim-my-run-" in res.headers["content-disposition"]
