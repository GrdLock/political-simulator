import pytest
from test_elections_support import Harness, install, justices_active, run_months

from polsim.contracts.common import COUNTRIES
from polsim.contracts.institutions import CourtCase
from polsim.contracts.people import Justice
from polsim.judiciary import court, deps
from polsim.judiciary.court import decision_month, run_month
from polsim.judiciary.voting import BENCH_LEAN, cites_constitution, constitution_index, ruling_of


async def court_months(h, months, start=1, **kw):
    await run_months(h, months, start=start, **kw)


async def test_nine_confirmations_in_first_year_two_per_month(monkeypatch):
    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    await run_months(h, 12, courts=True)
    for c in COUNTRIES:
        cs = h.world.countries[c]
        conf = [e for e in h.of("justice.confirmed", c)]
        assert len(conf) == 9 and len(justices_active(cs)) == 9
        assert {j.seat for j in justices_active(cs)} == set(range(1, 10))
        noms = [e.month for e in h.of("justice.nominated", c)]
        assert all(noms.count(m) <= 2 for m in set(noms)) and max(noms) <= 6
        j = justices_active(cs)[0]
        assert j.appointed_by == cs.institutions.president_id and j.judicial_philosophy.split(":")[0]
        assert j.confirmation_vote[0] > j.confirmation_vote[1]
    assert "persona_generation" in h.llm.calls


async def test_rejected_nominees_are_replaced(monkeypatch):
    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    h.reject_next = 4  # the first four Senate votes anywhere reject
    await run_months(h, 12, courts=True)
    assert len(h.of("justice.rejected")) == 4
    for c in COUNTRIES:
        cs = h.world.countries[c]
        assert len(justices_active(cs)) == 9
        assert all(not (not j.active and j.confirmed_month == 0) for j in cs.justices.values())  # no limbo nominees


async def test_vacancy_parity_across_countries(monkeypatch):
    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    await run_months(h, 240, courts=True)
    seq = {c: [(e.month, e.payload["justice"].seat, e.payload["reason"]) for e in h.of("justice.vacated", c)] for c in COUNTRIES}
    assert seq["R"] == seq["D"] == seq["L"] and seq["R"], seq
    for c in COUNTRIES:
        assert len(justices_active(h.world.countries[c])) == 9  # seats are refilled


def _court_with_case(h, c, *, tags=("first_amendment",), n_changes=2, label="Pragmatist", fit=0.0, source="bill"):
    cs = h.world.countries[c]
    for i in range(1, 10):
        j = Justice(
            id=f"{c}-justice-{i:04d}", country=c, name=f"Justice {i}", seat=i, appointed_by="x", appointed_by_name="X",
            confirmation_vote=(60, 40), confirmed_month=i, judicial_philosophy=f"{label}: test", age=60,
            ideology_vector={"market": 0.0, "austerity": 0.0, "tradition": 0.0, "authority": 0.0, "green": 0.0},
        )
        cs.justices[j.id] = j
    h.set_month(10)
    law = h.add_law(c, list(tags), n_changes=n_changes, source=source)
    case = CourtCase(id=f"{c}-case-0001", country=c, name="Petitioners v. T", law_id=law.id, question="q",
                     constitutional_tags=list(tags) or ["separation_of_powers"], filed_month=10, stage="granted")
    cs.cases[case.id] = case
    return cs, law, case


async def _decide(h, c, case, fit_value, monkeypatch):
    monkeypatch.setattr(deps, "ideology_fit", lambda v, ch, s: fit_value)
    monkeypatch.setattr(court, "jitter", lambda seed, seat, tags: 0.0)
    # only differences within the bench count, so a ruling is set through the law's legal weakness
    monkeypatch.setattr(court, "legal_weakness", lambda seed, law: BENCH_LEAN - fit_value)
    h.set_month(decision_month(h.ctx, case))
    await run_month(h.ctx, c)


@pytest.mark.parametrize("fit,ruling", [(0.9, "uphold"), (-0.9, "strike"), (-0.05, "partial")])
async def test_each_ruling_type_updates_laws(monkeypatch, fit, ruling):
    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    cs, law, case = _court_with_case(h, "R")
    await _decide(h, "R", case, fit, monkeypatch)
    assert case.stage == "decided" and case.ruling == ruling
    assert sum(case.vote_split) == 9 and case.vote_split[0] >= 5
    assert law.court_history[-1].case_id == case.id and law.court_history[-1].ruling == ruling
    month = case.decided_month
    if ruling == "uphold":
        assert law.status == "active" and law.ended_month is None and not case.struck_levers
        assert all(ch.struck_month is None for ch in law.lever_changes)
    elif ruling == "strike":
        assert law.status == "struck" and law.ended_month == month
        assert set(case.struck_levers) == {ch.lever_id for ch in law.lever_changes}
    else:
        assert law.status == "partially_struck" and law.ended_month is None
        struck = [ch for ch in law.lever_changes if ch.struck_month == month]
        kept = [ch for ch in law.lever_changes if ch.struck_month is None]
        assert struck and kept and {ch.lever_id for ch in struck} == set(case.struck_levers)
    assert cs.precedents[-1].case_id == case.id and cs.precedents[-1].tags == case.constitutional_tags
    types = {e.type for e in h.events if e.country == "R" and e.month == month}
    assert {"case.updated", "law.updated", "precedent.added", "headline"} <= types
    # opinions: majority always, 60-100 words, cites an Article or a tag
    idx = constitution_index(h.static.constitution)
    kinds = [o.kind for o in case.opinions]
    assert kinds[0] == "majority" and ("dissent" in kinds or case.vote_split[1] == 0)
    for o in case.opinions:
        assert 60 <= len(o.text.split()) <= 100 and cites_constitution(o.text, case.constitutional_tags, idx)
        assert o.id in cs.justices[o.justice_id].opinion_ids
    assert case.majority_summary


async def test_effective_levers_follow_rulings(monkeypatch):
    from polsim.common.levers import effective_levers

    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    cs, law, case = _court_with_case(h, "D")
    base = h.static.baseline_levers
    before = effective_levers(base, [law], 40)
    await _decide(h, "D", case, -0.9, monkeypatch)
    after = effective_levers(base, [law], case.decided_month + 1)
    assert any(before[k] != base[k] for k in before) and all(after[k] == base[k] for k in after)


async def test_precedent_shifts_later_votes_on_same_tags(monkeypatch):
    from polsim.judiciary.voting import p_strike, precedent_lean

    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    cs, law, case = _court_with_case(h, "L")
    j = next(iter(cs.justices.values()))
    assert precedent_lean(cs, ["first_amendment"])[0] == 0.0
    p0 = p_strike(j, 0.0, 1, False, 0.0)
    await _decide(h, "L", case, -0.9, monkeypatch)  # strike
    prec, hits = precedent_lean(cs, ["first_amendment"])
    assert prec > 0.5 and len(hits) == 1
    assert p_strike(j, 0.0, 1, False, prec) > p0
    assert precedent_lean(cs, ["taxing_power"])[0] == 0.0


async def test_swing_justice_votes_from_llm_and_bad_text_is_replaced(monkeypatch):
    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    cs, law, case = _court_with_case(h, "R")
    seen = {}

    def responder(fb):
        seen["fb"] = fb
        for s in fb.swing_votes:
            s.vote = "strike"
        fb.majority_opinion = "too short"
        fb.dissent = "also short"
        return fb

    h.llm.responders["justice_opinion"] = responder
    await _decide(h, "R", case, -0.05, monkeypatch)  # all nine justices are swing votes at p ~ 0.55 (only 4 may be)
    assert h.llm.calls.count("justice_opinion") == 1  # ONE batched call per case
    assert case.ruling == "uphold" or case.vote_split[0] >= 5
    swing = {s.justice_id for s in seen["fb"].swing_votes}
    assert 1 <= len(swing) <= 4
    assert all(60 <= len(o.text.split()) <= 100 for o in case.opinions)  # fallback text substituted


async def test_ruling_of_majority_rules():
    assert ruling_of({"a": "uphold", "b": "strike", "c": "partial"}) == ("partial", 2, 1)
    assert ruling_of({"a": "uphold", "b": "uphold", "c": "strike"}) == ("uphold", 2, 1)
    assert ruling_of({"a": "strike", "b": "strike", "c": "partial"}) == ("strike", 2, 1)


async def test_petitions_cert_votes_and_decision_timing(monkeypatch):
    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    await run_months(h, 10, courts=True)  # court seated
    for c in COUNTRIES:
        cs = h.world.countries[c]
        law = h.add_law(c, ["first_amendment", "due_process", "commerce_clause"], title="Big Law")
        law.enacted_month = 10
    # many months, with the opposition scaling and one challenge per law
    await run_months(h, 80, start=11, courts=True)
    seen = 0
    for c in COUNTRIES:
        cs = h.world.countries[c]
        assert len({x.law_id for x in cs.cases.values()}) == len(cs.cases)  # one challenge per law
        for case in cs.cases.values():
            seen += 1
            law = cs.laws[case.law_id]
            assert 0 < case.filed_month - law.enacted_month <= 24
            if case.stage in ("granted", "decided"):
                assert len(case.cert_votes) >= 4
            if case.stage == "denied":
                assert len(case.cert_votes) < 4
            if case.stage == "decided":
                assert 3 <= case.decided_month - case.filed_month - 1 <= 9
    assert seen >= 1


async def test_opposition_scales_challenge_probability(monkeypatch):
    h = Harness()
    await h.setup()
    cs = h.world.countries["R"]
    law = h.add_law("R", ["first_amendment"])
    untagged = h.add_law("R", [], source="executive_order")
    assert court.challenge_probability(h.ctx, cs, law) > court.challenge_probability(h.ctx, cs, untagged)
    cit = next(iter(cs.citizens.values()))
    cit.stance_on_bills[law.bill_id or ""] = 0.9  # type: ignore[index]
    low = court.challenge_probability(h.ctx, cs, law)
    cit.stance_on_bills[law.bill_id or ""] = -0.9  # type: ignore[index]
    assert court.challenge_probability(h.ctx, cs, law) > low
    two = h.add_law("R", ["first_amendment", "due_process"])
    assert court.challenge_probability(h.ctx, cs, two) > court.challenge_probability(h.ctx, cs, h.add_law("R", ["first_amendment"]))


async def test_at_most_two_decided_cases_per_year_on_average(monkeypatch):
    h = Harness()
    install(h, monkeypatch)
    await h.setup()
    await run_months(h, 240, courts=True, laws_every=1)
    for c in COUNTRIES:
        cs = h.world.countries[c]
        decided = [x for x in cs.cases.values() if x.stage == "decided"]
        assert 0 < len(decided) <= 2 * 20
        for y in range(20):
            assert sum(1 for x in cs.cases.values() if x.stage != "denied" and 12 * y < x.filed_month <= 12 * (y + 1)) <= 4


async def test_judiciary_determinism(monkeypatch):
    dumps = []
    for _ in range(2):
        h = Harness()
        install(h, monkeypatch)
        await h.setup()
        await run_months(h, 120, courts=True, laws_every=3)
        dumps.append({c: h.world.countries[c].model_dump_json() for c in COUNTRIES})
    assert dumps[0] == dumps[1]


def test_relative_fits_ignore_how_much_the_whole_bench_likes_a_law():
    from polsim.judiciary.voting import BENCH_LEAN, relative_fits

    a, b = relative_fits({"x": 0.9, "y": 0.5}), relative_fits({"x": 0.2, "y": -0.2})
    assert all(abs(a[k] - b[k]) < 1e-9 for k in a)
    assert abs(sum(a.values()) / 2 - BENCH_LEAN) < 1e-9
