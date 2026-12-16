import json

import pytest
from test_elections_support import Harness, install, run_months, seated

from polsim.contracts.common import COUNTRIES
from polsim.contracts.world import WorldState
from polsim.elections.electorate import turnout
from polsim.elections.run import run_elections
from polsim.elections.terms import begin_terms


def max_terms_in_a_row(founder, winners):
    """Terms held in a row by one person; the founding president already holds term 1."""
    seq = [founder, *winners]
    run = longest = 0
    prev = None
    for w in seq:
        run = run + 1 if w == prev else 1
        longest, prev = max(longest, run), w
    return longest


def elections(h, c, kind=None, phase="general"):
    return [e for e in h.world.countries[c].elections if e.phase == phase and (kind is None or e.kind == kind)]


async def test_calendar_staggered_terms_and_term_limits(monkeypatch):
    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    founders = {c: h.world.countries[c].institutions.president_id for c in COUNTRIES}
    await run_months(h, 12 * 20, courts=False)
    for c in COUNTRIES:
        cs = h.world.countries[c]
        months = {(k): [(e.month - 1) // 12 + 1 for e in elections(h, c, k)] for k in ("house", "senate", "president")}
        assert months["house"] == list(range(2, 21, 2))
        assert months["senate"] == list(range(2, 21, 2))
        assert months["president"] == [4, 8, 12, 16, 20]
        assert all((e.month - 1) % 12 + 1 == 11 for e in cs.elections)
        # senate classes rotate 1,2,3,1,...: every seat contested once per 6 years
        seats = [frozenset(r.seat for r in e.races) for e in elections(h, c, "senate")]
        assert len(set(seats[:3])) == 3 and seats[0] == seats[3]
        # terms stay staggered and current at the end of year 20 (month 240 = December)
        sen = seated(cs, "senator")
        assert {p.senate_class for p in sen} == {1, 2, 3}
        assert len({p.term_ends_month for p in sen}) == 3
        assert all((p.term_ends_month or 0) >= 240 for p in cs.politicians.values() if p.role != "former")
        # two-term limit: nobody served more than two presidential terms
        pres = [p for p in cs.politicians.values() if p.role in ("president",)]
        assert len(pres) == 1 and pres[0].terms_served <= 2
        winners = [next(r.winner_id for r in e.races if r.seat == "President") for e in elections(h, c, "president")]
        assert max_terms_in_a_row(founders[c], winners[:-1]) <= 2  # the year-20 winner is never sworn in
        assert sum(1 for e in cs.elections if e.kind == "president") == 5 * 2
        assert all(p.terms_served <= 2 for p in cs.politicians.values() if p.role in ("president", "vice_president"))


async def test_incumbent_president_is_term_limited(monkeypatch):
    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    founders = {c: h.world.countries[c].institutions.president_id for c in COUNTRIES}
    await run_months(h, 12 * 8 + 2, courts=False)
    for c in COUNTRIES:
        cs = h.world.countries[c]
        wins = [next(r for r in e.races if r.seat == "President") for e in elections(h, c, "president")]
        assert len(wins) == 2
        assert max_terms_in_a_row(founders[c], [w.winner_id for w in wins]) <= 2
        pres = cs.politicians[cs.institutions.president_id or ""]
        assert pres.terms_served <= 2 and pres.id == wins[1].winner_id


async def test_congressional_term_limit_lever(monkeypatch):
    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    heavy = {}
    for c in COUNTRIES:
        cs = h.world.countries[c]
        cs.levers["gov_term_limit_years"] = 4.0
        heavy[c] = {p.id for p in seated(cs, "representative") if (p.terms_served + 1) * 2 > 4}
        assert heavy[c]
    await run_months(h, 12 * 2 + 1, courts=False)
    for c in COUNTRIES:
        cs = h.world.countries[c]
        assert not (heavy[c] & {p.id for p in seated(cs, "representative")})
        house = next(e for e in cs.elections if e.kind == "house" and e.phase == "primary")
        assert not any(r.incumbent_won and r.winner_id in heavy[c] for r in house.races)


async def test_locked_mode_never_changes_party(monkeypatch):
    h = Harness(open_mode=False)
    install(h, monkeypatch)
    await h.setup()
    await run_months(h, 12 * 12, courts=False)
    for c in COUNTRIES:
        cs = h.world.countries[c]
        assert {p.party for p in cs.politicians.values()} == {c}
        assert all(r.winner_party == c for e in cs.elections for r in e.races)
        assert cs.politicians[cs.institutions.president_id or ""].party == c  # type: ignore[index]


async def test_open_mode_can_change_control(monkeypatch):
    h = Harness(open_mode=True)
    install(h, monkeypatch)
    await h.setup()
    await run_months(h, 12 * 20, courts=False)
    changed = 0
    for c in COUNTRIES:
        cs = h.world.countries[c]
        parties = {p.party for p in cs.politicians.values() if p.role in ("representative", "senator")}
        changed += len(parties - {c})
        assert all(set(e.popular_vote) <= {"R", "D", "L"} for e in cs.elections)
    assert changed > 0
    assert any(
        h.world.countries[c].politicians[h.world.countries[c].institutions.president_id or ""].party != c  # type: ignore[index]
        for c in COUNTRIES
    ) or any(e.seats_after != e.seats_before for c in COUNTRIES for e in h.world.countries[c].elections)


async def test_factions_react_to_approval(monkeypatch):
    results = {}
    for approval in (25.0, 75.0):
        h = Harness()
        install(h, monkeypatch)
        await h.setup()
        for c in COUNTRIES:
            h.world.countries[c].metrics["approval"] = approval
        before = {c: dict(h.world.countries[c].factions_balance) for c in COUNTRIES}
        await run_months(h, 12 * 2 + 1, courts=False)
        lost = 0
        moved = 0
        for c in COUNTRIES:
            e = [x for x in h.world.countries[c].elections if x.kind == "house" and x.phase == "primary"][0]
            lost += sum(1 for r in e.races if r.incumbent_won is False)
            moved += sum(abs(h.world.countries[c].factions_balance.get(k, 0) - before[c].get(k, 0)) for k in before[c])
        results[approval] = (lost, moved)
    assert results[25.0][0] > results[75.0][0] + 15
    assert results[25.0][1] >= results[75.0][1]


async def test_no_state_lost_in_json_round_trip_between_november_and_january(monkeypatch):
    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    await run_months(h, 12 * 4 - 1, courts=False)  # through November of year 4 (house, senate, president)
    assert any(e.kind == "president" for e in h.world.countries["D"].elections)
    raw = h.world.model_dump_json()
    h2 = Harness()
    h2.events = []
    world2 = WorldState.model_validate_json(raw)
    ctx2 = h2.make_ctx(world2)
    h.set_month(12 * 4 + 1)  # the January inauguration
    world2.month, world2.sim_date = h.world.month, h.world.sim_date
    for c in COUNTRIES:
        await begin_terms(h.ctx, c)
        await begin_terms(ctx2, c)
    assert json.loads(h.world.model_dump_json()) == json.loads(world2.model_dump_json())
    for c in COUNTRIES:
        cs = h.world.countries[c]
        pres = cs.politicians[cs.institutions.president_id or ""]
        assert pres.role == "president" and (pres.term_ends_month or 0) == 12 * 4 - 1 + 1 + 48
        assert all(p.role != "former" or p.id not in {r.winner_id for e in cs.elections if e.month == 47 for r in e.races}
                   for p in cs.politicians.values())


async def test_sworn_in_winners_and_pruning(monkeypatch):
    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    await run_months(h, 12 * 2 + 1, courts=False)
    for c in COUNTRIES:
        cs = h.world.countries[c]
        e = [x for x in cs.elections if x.kind == "house" and x.phase == "general"][0]
        seated_ids = {p.id for p in seated(cs, "representative")}
        assert seated_ids == {r.winner_id for r in e.races}
        assert len(seated_ids) == h.world.run_config.house_size
        # former members are kept only when something references them
        for p in cs.politicians.values():
            if p.role == "former":
                refs = {b.sponsor_id for b in cs.bills.values()} | {r.winner_id for ev in cs.elections if ev.month >= 22 for r in ev.races}
                assert p.id in refs or p.id in {j.appointed_by for j in cs.justices.values()}


async def test_one_batched_pitch_call_and_persona_contests(monkeypatch):
    h = Harness()
    log: list[list] = []
    install(h, monkeypatch, log)
    await h.setup()
    await run_months(h, 12 * 2 - 1, courts=False)
    assert h.llm.calls.count("president") == 0 and len(log) == 3
    assert all(3 <= len(x) <= 5 for x in log)
    log.clear()
    h.llm.calls.clear()
    await run_months(h, 12 * 4 - 1, start=12 * 2, courts=False)
    assert h.llm.calls.count("president") == 3  # one per country at the year-4 presidential election
    assert all(4 <= len(x) <= 6 for x in log[-3:])
    summary = next(e for e in h.world.countries["R"].elections if e.kind == "president").summary
    assert "Campaign statements" in summary


async def test_events_emitted(monkeypatch):
    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    await run_months(h, 12 * 4 + 1, courts=False)
    for t in ("election.held", "politicians.updated", "institutions.updated", "headline"):
        assert h.of(t, "R")
    held = h.of("election.held", "R")
    assert {e.payload["election"].kind for e in held} == {"house", "senate", "president"}


async def test_determinism(monkeypatch):
    dumps = []
    for _ in range(2):
        h = Harness()
        install(h, monkeypatch)
        await h.setup()
        await run_months(h, 12 * 6 + 1, courts=False)
        dumps.append(h.world.model_dump_json())
    assert dumps[0] == dumps[1]


def test_turnout_effects_are_small_and_monotone():
    base = turnout({}, 40.0, 0.5, False)
    assert turnout({"lib_voting_access": 90.0}, 40.0, 0.5, False) > base
    assert turnout({"lib_voter_id": 1.0}, 40.0, 0.5, False) < base
    assert turnout({}, 60.0, 0.5, False) > base
    assert turnout({}, 40.0, 0.9, False) > base
    assert turnout({}, 40.0, 0.5, True) > base
    assert abs(turnout({"lib_voter_id": 1.0}, 40.0, 0.5, False) - base) < 0.02


async def test_scandal_hits_same_slot_by_same_amount():
    from polsim.contracts.world import Shock

    h = Harness()
    await h.setup()
    h.world.shock_schedule = [
        Shock(id="s1", type="scandal", name="Scandal", start_month=5, duration_months=1, severity=0.5, target_role="president"),
        Shock(id="s2", type="scandal", name="Scandal", start_month=5, duration_months=1, severity=0.2, target_role="senator"),
    ]
    h.set_month(5)
    before = {c: {p.id: p.approval for p in h.world.countries[c].politicians.values()} for c in COUNTRIES}
    for c in COUNTRIES:
        await run_elections(h.ctx, c)
    drops = {}
    for c in COUNTRIES:
        cs = h.world.countries[c]
        diff = {pid: round(before[c][pid] - p.approval, 1) for pid, p in cs.politicians.items() if p.approval != before[c][pid]}
        drops[c] = sorted(diff.values())
        assert drops[c] == [6.0, 15.0]
        assert cs.politicians[cs.institutions.president_id or ""].approval == before[c][cs.institutions.president_id or ""] - 15  # type: ignore[index]
    sen_ids = {c: [pid for pid, p in h.world.countries[c].politicians.items() if p.approval != before[c][pid] and p.role == "senator"] for c in COUNTRIES}
    assert len({tuple(x.split('-', 1)[1] for x in v) for v in sen_ids.values()}) == 1  # same senator slot in every country


def summarize(h):
    out = {}
    for c in COUNTRIES:
        cs = h.world.countries[c]
        gen = [e for e in cs.elections if e.phase == "general"]
        out[c] = {
            "elections": len(gen), "races": sum(len(e.races) for e in gen),
            "incumbents_returned": sum(1 for e in cs.elections if e.phase == "primary" or h.world.run_config.open_mode
                                       for r in e.races if r.incumbent_won),
            "justices_confirmed": len(h.of("justice.confirmed", c)), "vacancies": len(h.of("justice.vacated", c)),
            "rejected": len(h.of("justice.rejected", c)),
            "cases": len(cs.cases), "decided": sum(1 for x in cs.cases.values() if x.stage == "decided"),
            "denied": sum(1 for x in cs.cases.values() if x.stage == "denied"),
            "rulings": {k: sum(1 for x in cs.cases.values() if x.ruling == k) for k in ("uphold", "strike", "partial")},
            "precedents": len(cs.precedents), "events": sum(1 for e in h.events if e.country == c),
        }
    return out


@pytest.mark.slow
@pytest.mark.parametrize("open_mode", [False, True])
async def test_twenty_years_all_parties_with_fakes(monkeypatch, open_mode):
    h = Harness(open_mode=open_mode)
    install(h, monkeypatch)
    await h.setup()
    await run_months(h, 240, laws_every=3)
    s = summarize(h)
    for c in COUNTRIES:
        cs = h.world.countries[c]
        assert s[c]["justices_confirmed"] == 9 + s[c]["vacancies"] + 0 * s[c]["rejected"]
        assert sum(1 for j in cs.justices.values() if j.active) == 9
        assert s[c]["elections"] == 10 + 10 + 5
        assert all(0.3 <= e.turnout <= 0.85 for e in cs.elections if e.phase == "general")
        assert len(seated(cs, "representative")) == h.world.run_config.house_size
        assert len(seated(cs, "senator")) == h.world.run_config.senate_size
        assert s[c]["decided"] <= 40
        if not open_mode:
            assert {p.party for p in cs.politicians.values()} == {c}
    print(f"\n20-year summary (open_mode={open_mode}):", s)
