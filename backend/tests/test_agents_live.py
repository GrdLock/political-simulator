"""Manual live check against a local Ollama (never the plan or api profiles).

    $env:POLSIM_LIVE="1"; uv run pytest tests/test_agents_live.py -s -m live
"""

import os
import statistics

import pytest

from polsim.agents import citizens as cz
from polsim.agents.gateway import Gateway
from polsim.config import load_static
from polsim.contracts.common import COUNTRIES
from polsim.contracts.events import LLMCallRecord
from polsim.contracts.interfaces import SimContext
from polsim.contracts.legislation import Bill
from polsim.contracts.people import LifeEvent
from polsim.contracts.world import CountryState, RunConfig, WorldState

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("POLSIM_LIVE") != "1", reason="set POLSIM_LIVE=1 to call the local Ollama"),
]


def build(static, n=24):
    from polsim.population.model import Population

    pop = Population(static)
    frame = pop.generate(42, 3000)
    cfg = RunConfig(seed=42, years=1, personas_per_country=n)
    countries, events = {}, []
    for c in COUNTRIES:
        cits = {p.id: p for p in pop.sample_personas(frame, c, 42, n)}
        for i, p in enumerate(cits.values()):
            if i % 4 == 0:
                p.life_feed = [LifeEvent(month=2, text="Lost a job and started looking for work.", impact=-0.7)]
            elif i % 4 == 1:
                p.life_feed = [LifeEvent(month=2, text="Household income rose 14% to $58,400 a year.", impact=0.5)]
            elif i % 4 == 2:
                p.life_feed = [LifeEvent(month=1, text="Lost health insurance.", impact=-0.5)]
        m = dict(static.baseline_metrics)
        m["unemployment"] += 0.8
        bills = {
            f"{c}-bill-0001": Bill(id=f"{c}-bill-0001", country=c, title="Raise the federal minimum wage", sponsor_id="x", text="t",
                                   stage="floor_debate", introduced_month=1),
            f"{c}-bill-0002": Bill(id=f"{c}-bill-0002", country=c, title="Lower the corporate income tax rate", sponsor_id="x", text="t",
                                   stage="committee_markup", introduced_month=2),
        }
        countries[c] = CountryState(id=c, name=f"Country {c}", label_party=c, levers=dict(static.baseline_levers), metrics=m,
                                    citizens=cits, bills=bills)
    world = WorldState(run_id="live", month=3, sim_date="2025-03-31", seed=42, run_config=cfg, countries=countries)
    recs: list[LLMCallRecord] = []
    gw = Gateway(static, "local", on_call=recs.append)

    def emit(type, payload, country=None):
        events.append((type, payload, country))

    return SimContext(world=world, frames={}, llm=gw, emit=emit, static=static, config=cfg), events, recs  # type: ignore[arg-type]


async def test_live_discussion_and_poll_on_ollama():
    static = load_static()
    ctx, events, recs = build(static)
    for c in COUNTRIES:
        await cz.run_month(ctx, c)
    chatter = [r for r in recs if r.purpose == "citizen_chatter"]
    polls = [r for r in recs if r.purpose == "poll_response"]
    first_try = [r for r in recs if r.attempts == 1 and r.ok]
    groups = [r for r in recs if r.attempts == 1]
    valid = len(first_try) / max(1, len(groups))
    print(f"\ncalls={len(recs)} first-try valid={valid:.0%} fallbacks={sum(r.used_fallback for r in recs)}")
    for name, rs in (("chatter", chatter), ("poll", polls)):
        lat = [r.latency_ms for r in rs]
        print(f"{name}: n={len(rs)} median latency={statistics.median(lat) / 1000:.1f}s out_tokens={statistics.mean(r.output_tokens for r in rs):.0f}")
    for c in COUNTRIES:
        cs = ctx.country(c)
        print(f"\n== Country {c} ==")
        for p in cs.posts[:8]:
            lean = cs.citizens[p.citizen_id].party_id
            print(f"[{lean}] {p.citizen_name} ({p.topic}, {p.sentiment:+.1f}): {p.text}")
        pr = cs.polls[-1]
        print("poll:", pr.approval, pr.top_issues, pr.bill_support, pr.sample_size)
    assert valid >= 0.9
    assert not any(r.used_fallback for r in recs)
