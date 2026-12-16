"""Legislature tests: alignment, votes, organization, the bill pipeline, compiler, budget, determinism."""

import asyncio
import collections
import dataclasses

import pytest
from test_legislature_support import (
    FakeLLM,
    make_ctx,
    organize_all,
    run_months,
    set_month,
    sim_override,
    with_catalog,
)

from polsim.config import load_static
from polsim.contracts.common import COUNTRIES
from polsim.contracts.legislation import Bill, LeverChange, Vote
from polsim.contracts.policy import CatalogLeverChange, PartySupport, PolicyCatalogEntry, SupportSource
from polsim.legislature import agenda, compiler, congress
from polsim.legislature.alignment import ideology_fit
from polsim.legislature.organize import organize_congress
from polsim.legislature.presentment import PresidentDecision
from polsim.legislature.util import TERMINAL, chamber_members
from polsim.legislature.votes import LegVote, LegVoteBatch, hold_vote

STATIC = load_static()
SIGN = {"president": lambda prompt, schema, fb: PresidentDecision(decision="sign", message="Signed.")}
VETO = {"president": lambda prompt, schema, fb: PresidentDecision(decision="veto", message="Returned unsigned.")}


def entry(eid, changes, support=0.9, domain="taxes", tags=()):
    return PolicyCatalogEntry(
        id=eid, name=f"Test {eid}", description=f"Test bill {eid}.", domain=domain,
        lever_changes=[CatalogLeverChange(lever_id=lv, op=op, value=v, phase_in_years=1.0) for lv, op, v in changes],
        party_support=PartySupport(R=0.5, D=0.5, L=0.5),
        faction_support={f: support for f in STATIC.factions}, support_sources=[SupportSource(title="t")],
        constitutional_tags=list(tags),
    )


def add_bill(ctx, c, eid, chamber="house", refs=None):
    cs = ctx.country(c)
    sponsor = chamber_members(cs, chamber)[0]
    return agenda._new_placeholder(
        ctx, c, title=eid, summary=f"Summary of {eid}.", sponsor=sponsor, chamber=chamber, refs=refs or [eid], tags=[],
        planned=ctx.month, year=0,
    )


async def drive(ctx, c, bill, first=1, last=24):
    """Step one bill month by month. Returns the month it reached a terminal stage (or None)."""
    dirty: set[str] = set()
    for m in range(first, last + 1):
        set_month(ctx, m)
        for _ in range(10):
            if bill.stage in TERMINAL or not await congress.step_bill(ctx, c, bill, dirty):
                break
        if bill.stage in TERMINAL:
            return m
    return None


def add_threshold_law(ctx, c, value):
    from polsim.contracts.legislation import Law

    ctx.country(c).laws["law-thr"] = Law(
        id="law-thr", country=c, bill_id=None, title="Filibuster rule", enacted_month=1, effective_month=1,
        lever_changes=[LeverChange(lever_id="gov_filibuster_threshold", from_value=60.0, to_value=value, phase_in_years=0)],
    )


def script_votes(monkeypatch, script=None):
    """Replace congress.bill_vote with scripted results: script(stage, chamber, bill) -> 'passed' | 'failed'."""
    log: list[tuple[str, str, float]] = []

    async def fake(ctx, c, bill, *, chamber, stage, subject, threshold, members=None, label=None, dirty=None):
        res = script(stage, chamber, bill) if script else "passed"
        cs = ctx.country(c)
        vid = ctx.new_id(c, "vote", cs.votes)
        ok = res == "passed"
        v = Vote(
            id=vid, country=c, chamber=chamber, stage=stage, bill_id=bill.id, subject=subject, month=ctx.month,
            member_votes={}, yeas=45 if ok else 10, nays=10 if ok else 45, threshold=threshold, result=res,
        )
        cs.votes[vid] = v
        bill.vote_ids.append(vid)
        ctx.emit("vote.held", {"vote": v}, c)
        log.append((stage, chamber, threshold))
        return v

    monkeypatch.setattr(congress, "bill_vote", fake)
    return log


async def setup(entries, llm=None, **leg):
    static = with_catalog(STATIC, entries)
    if leg:
        static = sim_override(static, **leg)
    ctx, events = make_ctx(static, llm=llm or FakeLLM(SIGN))
    await organize_all(ctx)
    return ctx, events


# ------------------------------------------------------------------ alignment
def test_ideology_fit_sign_and_bounds():
    market_right = {"market": 1.0}
    raise_tax = LeverChange(lever_id="tax_corporate", from_value=0.0, to_value=15.0)
    cut_tax = LeverChange(lever_id="tax_corporate", from_value=15.0, to_value=0.0)
    assert ideology_fit(market_right, [raise_tax], STATIC) < -0.1
    assert ideology_fit(market_right, [cut_tax], STATIC) > 0.1
    assert -1 <= ideology_fit({"market": -1.0}, [raise_tax] * 20, STATIC) <= 1
    assert ideology_fit({}, [raise_tax], STATIC) == 0.0


def test_ideology_fit_categorical_and_boolean():
    cat = LeverChange(lever_id="health_model", from_value="market", to_value="single_payer")
    assert ideology_fit({"market": -1.0, "austerity": -1.0}, [cat], STATIC) > 0.5
    assert ideology_fit({"market": 1.0, "austerity": 1.0}, [cat], STATIC) < -0.5
    on = LeverChange(lever_id="gov_balanced_budget_rule", from_value=False, to_value=True)
    off = LeverChange(lever_id="gov_balanced_budget_rule", from_value=True, to_value=False)
    assert ideology_fit({"austerity": 1.0}, [on], STATIC) > 0 > ideology_fit({"austerity": 1.0}, [off], STATIC)


# ------------------------------------------------------------------ votes
async def test_hold_vote_clear_cases_skip_llm_and_update_members():
    ctx, events = make_ctx()
    c = "R"
    cs = ctx.country(c)
    members = chamber_members(cs, "house")
    before = {m.id: (m.votes_cast, m.loyalty) for m in members}
    vote = await hold_vote(
        ctx, c, chamber="house", stage="floor", subject="Test bill", prescore=lambda p: 0.9 if p.faction != "R_FISC" else 0.1,
        threshold=0.5, context="ctx",
    )
    assert ctx.llm.count("legislator_vote") == 0
    assert vote.contested_member_ids == []
    assert vote.yeas + vote.nays == len(members) and vote.result == "passed"
    assert sum(t.yea for t in vote.tally) == vote.yeas
    assert 0 < len(vote.rationales) <= 4
    assert all(m.votes_cast == before[m.id][0] + 1 for m in members)
    assert any(m.loyalty != before[m.id][1] for m in members)
    assert cs.votes[vote.id] is vote
    assert [e.type for e in events if e.type == "vote.held"] == ["vote.held"]
    assert any(e.type == "politicians.updated" for e in events)


async def test_hold_vote_contested_batched_and_capped():
    llm = FakeLLM({"legislator_vote": lambda prompt, schema, fb: LegVoteBatch(votes=[
        LegVote(id=v.id, vote="nay", reason="Cost concerns.") for v in fb().votes])})
    ctx, _ = make_ctx(llm=llm)
    c = "D"
    vote = await hold_vote(
        ctx, c, chamber="house", stage="floor", subject="Close bill", prescore=lambda p: 0.5, threshold=0.5, context="x",
    )
    assert llm.count("legislator_vote") == 1  # one batched call
    assert len(vote.contested_member_ids) == 8  # max_llm_votes_per_floor_vote
    assert all(vote.member_votes[i] == "nay" for i in vote.contested_member_ids)
    assert any(r == "Cost concerns." for r in vote.rationales.values())


async def test_hold_vote_supermajority_threshold():
    ctx, _ = make_ctx()
    vote = await hold_vote(
        ctx, "L", chamber="senate", stage="cloture", subject="x", prescore=lambda p: 0.9 if p.id[-1] in "012345" else 0.1,
        threshold=0.6, context="x",
    )
    share = vote.yeas / (vote.yeas + vote.nays)
    assert vote.result == ("passed" if share >= 0.6 else "failed")


# ------------------------------------------------------------------ organization
async def test_organize_congress():
    ctx, events = make_ctx()
    for c in COUNTRIES:
        await organize_congress(ctx, c)
        cs = ctx.country(c)
        lead = cs.institutions.leadership
        assert set(lead) == {"speaker", "house_majority_leader", "senate_majority_leader"}
        assert lead["speaker"] != lead["house_majority_leader"]
        assert cs.politicians[lead["speaker"]].role == "representative"
        assert cs.politicians[lead["senate_majority_leader"]].role == "senator"
        names = {com.id for com in cs.institutions.committees.values()}
        assert len(names) == 16 and "house_ways_means" in names and "senate_rules" in names
        for com in cs.institutions.committees.values():
            assert com.chair_id in com.member_ids and 5 <= len(com.member_ids)
            assert all(cs.politicians[m].role == ("representative" if com.chamber == "house" else "senator") for m in com.member_ids)
        assert sum(1 for v in cs.votes.values() if v.stage == "leadership") > 16
    types = collections.Counter(e.type for e in events)
    assert types["institutions.updated"] == 3 and types["politicians.updated"] == 3
    n = ctx.country("R").institutions.congress_number
    await organize_congress(ctx, "R")
    assert ctx.country("R").institutions.congress_number == n + 1


async def test_organize_is_deterministic():
    a, _ = make_ctx(seed=3)
    b, _ = make_ctx(seed=3)
    await organize_congress(a, "D")
    await organize_congress(b, "D")
    assert a.country("D").institutions == b.country("D").institutions


# ------------------------------------------------------------------ compiler
def test_validate_changes_rules():
    exp = [LeverChange(lever_id="minimum_wage", from_value=0.0, to_value=15.0)]
    ok = [LeverChange(lever_id="minimum_wage", from_value=0.0, to_value=15.0)]
    assert compiler.validate_changes(ok, exp, STATIC) == []
    misread = [LeverChange(lever_id="minimum_wage", from_value=0.0, to_value=5.0)]
    assert any("you wrote 5" in e for e in compiler.validate_changes(misread, exp, STATIC))
    assert any("unknown lever" in e for e in compiler.validate_changes(
        [LeverChange(lever_id="nope", from_value=0.0, to_value=1.0)], None, STATIC))
    assert any("outside" in e for e in compiler.validate_changes(
        [LeverChange(lever_id="minimum_wage", from_value=0.0, to_value=99.0)], None, STATIC))
    assert any("no real change" in e for e in compiler.validate_changes(
        [LeverChange(lever_id="minimum_wage", from_value=5.0, to_value=5.0)], None, STATIC))
    assert any("not part of" in e for e in compiler.validate_changes(
        ok + [LeverChange(lever_id="tax_payroll", from_value=0.0, to_value=3.0)], exp, STATIC))
    assert compiler.validate_changes([], None, STATIC)


async def test_compile_misread_number_is_repaired_by_loop():
    """The model reads $15 as 5; the validate loop rejects it and the catalog fallback supplies 15."""
    def wrong(prompt, schema, fb):
        return compiler.CompileOut(changes=[compiler.ChangeOut(lever_id="minimum_wage", to_value=5.0)])

    e = entry("t_mw", [("minimum_wage", "set", 15.0)], domain="minimum_wage")
    ctx, _ = await setup([e], FakeLLM({**SIGN, "bill_compiler": wrong}))
    before = dict(compiler.STATS["D"])
    bill = add_bill(ctx, "D", "t_mw")
    from polsim.legislature.drafting import draft_bill

    await draft_bill(ctx, "D", bill)
    out = await compiler.compile_bill(ctx, "D", bill)
    assert out.validation_errors == [] and out.lever_changes[0].to_value == 15.0
    assert compiler.STATS["D"]["valid_first_pass"] == before["valid_first_pass"]
    assert compiler.STATS["D"]["valid_final"] == before["valid_final"] + 1
    assert 0 < compiler.compile_validity("D") <= 1


async def test_compile_unvalidated_misread_falls_back_for_catalog_bill():
    class NoValidate(FakeLLM):
        async def complete(self, purpose, *, validate=None, **kw):  # noqa: ANN001
            return await super().complete(purpose, validate=None, **kw)

    def wrong(prompt, schema, fb):
        return compiler.CompileOut(changes=[compiler.ChangeOut(lever_id="minimum_wage", to_value=5.0)])

    e = entry("t_mw2", [("minimum_wage", "set", 15.0)], domain="minimum_wage")
    ctx, _ = await setup([e], NoValidate({**SIGN, "bill_compiler": wrong}))
    bill = add_bill(ctx, "R", "t_mw2")
    from polsim.legislature.drafting import draft_bill

    await draft_bill(ctx, "R", bill)
    used = compiler.STATS["R"]["fallback_used"]
    out = await compiler.compile_bill(ctx, "R", bill)
    assert out.lever_changes[0].to_value == 15.0 and compiler.STATS["R"]["fallback_used"] == used + 1


async def test_compile_records_budget_impact():
    e = entry("t_infra", [("spend_infrastructure", "add", 1.0)], domain="spending")
    ctx, _ = await setup([e])
    bill = add_bill(ctx, "L", "t_infra")
    from polsim.legislature.drafting import draft_bill

    await draft_bill(ctx, "L", bill)
    assert 80 <= len(bill.text.split()) <= 150 and "1.5" in bill.text
    out = await compiler.compile_bill(ctx, "L", bill)
    assert 0.5 < out.budget_impact_estimate < 1.5 and bill.compiled is out


# ------------------------------------------------------------------ pipeline
FULL_PATH = [
    "drafted", "introduced", "referred", "committee_markup", "committee_vote", "scheduled", "floor_debate",
    "floor_vote", "other_chamber", "other_chamber", "presented", "signed", "enacted",
]


async def test_full_path_to_enacted(monkeypatch):
    log = script_votes(monkeypatch)
    e = entry("t_full", [("tax_corporate", "set", 20.0)])
    ctx, events = await setup([e])
    bill = add_bill(ctx, "R", "t_full")
    plain(monkeypatch)
    month = await drive(ctx, "R", bill)
    assert month is not None and bill.stage == "enacted"
    stages = [h.stage for h in bill.history]
    assert stages == FULL_PATH
    assert [h.month for h in bill.history] == sorted(h.month for h in bill.history)
    assert month - 1 >= 5  # spread over months, not one step
    assert bill.debate and 2 <= len(bill.debate) <= 3
    law = next(iter(ctx.country("R").laws.values()))
    assert law.bill_id == bill.id and law.lever_changes[0].to_value == 20.0
    assert law.effective_month == law.enacted_month + 3 and law.source == "bill"
    assert ("floor", "house", 0.5) in log and ("floor", "senate", 0.5) in log
    types = [x.type for x in events]
    assert "law.updated" in types and "headline" in types and "bill.updated" in types


async def _no_amendments(ctx, c, bill, chamber):
    return []


def plain(monkeypatch, amendments=False):
    """Skip the chair's gate (and amendments) so a scripted bill always makes progress."""
    monkeypatch.setattr(congress, "_hearing", _always_markup)
    if not amendments:
        monkeypatch.setattr(congress, "committee_markup", _no_amendments)


async def test_veto_then_override_succeeds(monkeypatch):
    script_votes(monkeypatch)
    ctx, events = await setup([entry("t_v1", [("tax_corporate", "set", 20.0)])], FakeLLM(VETO))
    plain(monkeypatch)
    bill = add_bill(ctx, "D", "t_v1")
    await drive(ctx, "D", bill)
    stages = [h.stage for h in bill.history]
    assert "vetoed" in stages and "override_vote" in stages and stages[-1] == "enacted"
    assert [v.stage for v in ctx.country("D").votes.values() if v.stage == "override"] == ["override", "override"]
    assert ctx.country("D").laws and any(e.type == "headline" and e.payload["kind"] == "veto" for e in events)


async def test_override_fails_in_senate(monkeypatch):
    script_votes(monkeypatch, lambda stage, ch, b: "failed" if stage == "override" and ch == "senate" else "passed")
    ctx, _ = await setup([entry("t_v2", [("tax_corporate", "set", 20.0)])], FakeLLM(VETO))
    plain(monkeypatch)
    bill = add_bill(ctx, "L", "t_v2")
    await drive(ctx, "L", bill)
    assert bill.stage == "died" and "Veto sustained" in bill.died_reason and not ctx.country("L").laws


async def test_real_override_threshold_is_two_thirds(monkeypatch):
    seen = []
    orig = congress.bill_vote

    async def spy(ctx, c, bill, **kw):
        seen.append((kw["stage"], kw["threshold"]))
        return await orig(ctx, c, bill, **kw)

    monkeypatch.setattr(congress, "bill_vote", spy)
    ctx, _ = await setup([entry("t_v3", [("tax_corporate", "set", 20.0)], support=1.0)], FakeLLM(VETO))
    plain(monkeypatch)
    bill = add_bill(ctx, "D", "t_v3")
    await drive(ctx, "D", bill, last=30)
    thr = [t for s, t in seen if s == "override"]
    assert thr and all(abs(t - 0.6667) < 1e-3 for t in thr)


async def test_cloture_uses_filibuster_lever_and_can_block(monkeypatch):
    log = script_votes(monkeypatch, lambda stage, ch, b: "failed" if stage == "cloture" else "passed")
    ctx, _ = await setup([entry("t_c1", [("tax_corporate", "set", 20.0)])])
    plain(monkeypatch)
    bill = add_bill(ctx, "R", "t_c1", chamber="senate")
    await drive(ctx, "R", bill)
    assert bill.stage == "died" and "cloture" in bill.died_reason.lower()
    cl = [t for s, ch, t in log if s == "cloture"]
    assert len(cl) == 2 and all(abs(t - 0.60) < 1e-9 for t in cl)
    assert sum(1 for h in bill.history if h.note == "cloture failed") == 1


async def test_cloture_threshold_follows_lever_and_majority_skips_it(monkeypatch):
    log = script_votes(monkeypatch)
    ctx, _ = await setup([entry("t_c2", [("tax_corporate", "set", 20.0)]), entry("t_c3", [("tax_payroll", "set", 5.0)])])
    plain(monkeypatch)
    add_threshold_law(ctx, "R", 67.0)
    set_month(ctx, 1)
    assert abs(congress._threshold_for_cloture(ctx, "R") - 0.67) < 1e-9
    bill = add_bill(ctx, "R", "t_c2", chamber="senate")
    await drive(ctx, "R", bill)
    assert bill.stage == "enacted" and ("cloture", "senate", 0.67) in log
    # a country whose threshold is a bare majority never holds a cloture vote
    log.clear()
    add_threshold_law(ctx, "D", 50.0)
    set_month(ctx, 3)
    assert ctx.country("D").levers["gov_filibuster_threshold"] == 50.0
    b2 = add_bill(ctx, "D", "t_c3", chamber="senate")
    await drive(ctx, "D", b2, first=3, last=30)
    assert b2.stage == "enacted" and not [x for x in log if x[0] == "cloture"]


async def test_conference_when_second_chamber_amends(monkeypatch):
    log = script_votes(monkeypatch)
    def amend(prompt, schema, fb):  # only the second chamber's markup runs (the hearing step is skipped)
        return schema(amendments=[{"lever_id": "tax_corporate", "new_value": 5.0, "text": "Smaller increase."}])

    e = entry("t_conf", [("tax_corporate", "set", 10.0)])
    ctx, _ = await setup([e], FakeLLM({**SIGN, "committee_amendment": amend}))
    plain(monkeypatch, amendments=True)
    bill = add_bill(ctx, "R", "t_conf")
    await drive(ctx, "R", bill)
    stages = [h.stage for h in bill.history]
    assert "conference" in stages and stages.index("conference") < stages.index("presented")
    assert bill.stage == "enacted"
    am = bill.amendments[0]
    assert am.adopted and am.chamber == "senate" and "tax_corporate" in am.text
    law = next(iter(ctx.country("R").laws.values()))
    assert law.lever_changes[0].to_value == 5.0  # the amended number reaches the law
    assert "5" in bill.text and sum(1 for s, ch, _ in log if s == "floor") >= 4


async def test_amendment_must_stay_in_bounds():
    def bad(prompt, schema, fb):
        return schema(amendments=[{"lever_id": "tax_corporate", "new_value": 400.0, "text": "x"}])

    e = entry("t_am", [("tax_corporate", "set", 10.0)])
    ctx, _ = await setup([e], FakeLLM({"committee_amendment": bad}))
    from polsim.legislature.drafting import committee_markup, draft_bill

    bill = add_bill(ctx, "R", "t_am")
    await draft_bill(ctx, "R", bill)
    bill.committee = "house_ways_means"
    ams = await committee_markup(ctx, "R", bill, "house")  # invalid proposal -> fallback (0-1 sane amendments)
    assert all(0 <= float(a.text.split("to_value=")[1].split("]")[0]) <= 50 for a in ams)


async def test_died_in_committee_no_hearing():
    e = entry("t_dead", [("tax_corporate", "set", 20.0)], support=0.0)
    ctx, events = await setup([e])
    bill = add_bill(ctx, "R", "t_dead")
    await drive(ctx, "R", bill)
    assert bill.stage == "died" and "did not schedule a hearing" in bill.died_reason
    assert [h.stage for h in bill.history][-2:] == ["referred", "died"]
    assert any(ev.type == "bill.updated" and ev.payload["bill"].stage == "died" for ev in events)


async def test_died_in_committee_vote(monkeypatch):
    script_votes(monkeypatch, lambda stage, ch, b: "failed" if stage == "committee" else "passed")
    ctx, _ = await setup([entry("t_cv", [("tax_corporate", "set", 20.0)], support=1.0)])
    monkeypatch.setattr(congress, "_hearing", _always_markup)
    bill = add_bill(ctx, "R", "t_cv")
    await drive(ctx, "R", bill)
    assert bill.stage == "died" and bill.died_reason.startswith("Failed in committee")


async def _always_markup(ctx, c, bill, dirty):
    congress.set_stage(ctx, c, bill, "committee_markup", bill.origin_chamber, "0 proposed, 0 adopted")
    return True


async def test_floor_vote_failure_and_expiry(monkeypatch):
    script_votes(monkeypatch, lambda stage, ch, b: "failed" if stage == "floor" else "passed")
    ctx, _ = await setup([entry("t_ff", [("tax_corporate", "set", 20.0)])])
    plain(monkeypatch)
    bill = add_bill(ctx, "R", "t_ff")
    await drive(ctx, "R", bill)
    assert bill.stage == "died" and "floor" in bill.died_reason
    # a bill still in committee when a new Congress starts lapses
    late = add_bill(ctx, "D", "t_ff", refs=["t_ff"])
    set_month(ctx, 25)
    congress.expire_congress(ctx, "D")
    assert late.stage == "died" and "Expired" in late.died_reason


async def test_invalid_compile_returns_to_committee_then_recovers(monkeypatch):
    script_votes(monkeypatch)
    ctx, _ = await setup([])
    cs = ctx.country("L")
    bill = Bill(
        id="L-bill-9001", country="L", title="Vague reform", sponsor_id=chamber_members(cs, "house")[0].id,
        text="The agency shall make things better across the board.", stage="floor_debate", introduced_month=1,
        committee="house_commerce_labor",
        history=[],
    )
    from polsim.contracts.legislation import StageEvent

    bill.history.append(StageEvent(stage="floor_debate", month=1, chamber="house"))
    cs.bills[bill.id] = bill
    dirty: set[str] = set()
    set_month(ctx, 1)
    await congress.step_bill(ctx, "L", bill, dirty)
    assert bill.stage == "committee_markup" and bill.history[-1].note.startswith("returned to committee")
    assert bill.compiled and bill.compiled.validation_errors and not bill.compiled.lever_changes
    # the committee redrafts with the errors; the redraft compiles and the bill goes on
    month = await drive(ctx, "L", bill, first=2, last=24)
    assert month is not None and bill.stage == "enacted"
    assert bill.compiled and not bill.compiled.validation_errors and bill.compiled.lever_changes
    assert len(ctx.country("L").laws) == 1


async def test_invalid_compile_dies_after_repeated_returns(monkeypatch):
    script_votes(monkeypatch)
    ctx, _ = await setup([])

    async def no_redraft(ctx_, c, bill, errors=None):
        return None

    monkeypatch.setattr(congress, "draft_bill", no_redraft)
    cs = ctx.country("R")
    from polsim.contracts.legislation import StageEvent

    bill = Bill(
        id="R-bill-9001", country="R", title="Vague reform", sponsor_id=chamber_members(cs, "house")[0].id,
        text="The agency shall do better.", stage="floor_debate", introduced_month=1, committee="house_rules",
        history=[StageEvent(stage="floor_debate", month=1, chamber="house")],
    )
    cs.bills[bill.id] = bill
    await drive(ctx, "R", bill, last=30)
    assert bill.stage == "died" and "enforceable" in bill.died_reason
    assert sum(1 for h in bill.history if h.note.startswith("returned")) == 2 and not cs.laws


async def test_repeal_marks_law_repealed(monkeypatch):
    script_votes(monkeypatch)
    ctx, events = await setup([entry("t_rp", [("tax_payroll", "set", 6.0)])])
    plain(monkeypatch)
    b1 = add_bill(ctx, "R", "t_rp")
    await drive(ctx, "R", b1)
    (law,) = ctx.country("R").laws.values()
    assert law.status == "active"
    rep = add_bill(ctx, "R", "x", refs=["plan:tax_payroll=0"])
    rep.title = f"Repeal of {law.title}"
    await drive(ctx, "R", rep, first=30, last=60)
    assert rep.stage == "enacted"
    assert law.status == "repealed" and law.ended_month is not None and law.ended_month > law.enacted_month
    assert any(e.type == "law.updated" and e.payload["change"] == "repealed" for e in events)
    from polsim.common.levers import effective_levers

    assert effective_levers(STATIC.baseline_levers, ctx.country("R").laws.values(), 200)["tax_payroll"] == 0.0


async def test_budget_enacted_and_year_recorded():
    ctx, events = await setup([])
    await run_months(ctx, 1, 14, countries=("D",), executive=False)
    cs = ctx.country("D")
    budgets = [b for b in cs.bills.values() if b.is_budget]
    assert budgets and budgets[0].catalog_refs[0].startswith("plan:")
    assert any(b.stage == "enacted" for b in budgets)
    passed = [e for e in events if e.type == "budget.passed"]
    assert passed and passed[0].payload["sim_year"] == 0 and cs.institutions.budget_year_passed == 0
    assert not cs.institutions.shutdown_active
    law = next(x for x in cs.laws.values() if x.bill_id == budgets[0].id)
    assert 1 <= len(law.lever_changes) <= 4
    for ch in law.lever_changes:  # modest moves
        lv = STATIC.levers[ch.lever_id]
        assert abs(ch.to_value - ch.from_value) <= 0.12 * (lv.max - lv.min) and lv.domain in ("spending", "taxes")


async def test_budget_failure_causes_shutdown_then_continuing_resolution(monkeypatch):
    def script(stage, ch, bill):
        return "failed" if bill.is_budget and stage == "floor" and ch == "house" and bill.introduced_month <= 12 else "passed"

    script_votes(monkeypatch, script)
    ctx, events = await setup([])
    await run_months(ctx, 1, 30, countries=("R",), executive=False)
    cs = ctx.country("R")
    started = [e for e in events if e.type == "shutdown.started"]
    ended = [e for e in events if e.type == "shutdown.ended"]
    assert len(started) == 1 and len(ended) == 1
    assert started[0].month == 12 and 13 <= ended[0].month <= 15
    assert not cs.institutions.shutdown_active
    crs = [v for v in cs.votes.values() if v.subject.startswith("Continuing resolution")]
    assert len(crs) >= 2 and all(v.stage == "budget" for v in crs)
    first_year = [b for b in cs.bills.values() if b.is_budget and b.introduced_month <= 12]
    assert 1 <= len(first_year) <= 3 and all(b.stage == "died" for b in first_year)
    # the next year's budget passes and is recorded for year index 1
    assert cs.institutions.budget_year_passed == 1
    assert any(e.type == "budget.passed" and e.payload["sim_year"] == 1 for e in events)


async def test_budget_enacted_during_shutdown_ends_it(monkeypatch):
    def script(stage, ch, bill):
        return "failed" if bill.is_budget and bill.introduced_month < 11 and stage == "floor" else "passed"

    script_votes(monkeypatch, script)
    ctx, events = await setup([])
    await run_months(ctx, 1, 18, countries=("L",), executive=False)
    # revision written in Nov/Dec passes in time or ends the shutdown when it lands
    assert not ctx.country("L").institutions.shutdown_active
    ends = [e.month for e in events if e.type == "shutdown.ended"]
    starts = [e.month for e in events if e.type == "shutdown.started"]
    assert len(ends) == len(starts)


# ------------------------------------------------------------------ agenda
async def test_agenda_respects_caps_novelty_and_original_option():
    ctx, _ = await setup([])
    await run_months(ctx, 1, 1, countries=("D",), executive=False)
    cs = ctx.country("D")
    drafts = [b for b in cs.bills.values() if not b.is_budget]
    assert 1 <= len(drafts) <= 14
    assert all(b.stage in ("drafted", "introduced") for b in drafts)
    refs = [r for b in drafts for r in b.catalog_refs]
    assert len(refs) == len(set(refs)) and all(r in STATIC.catalog for r in refs)
    # anything already tried is not picked again within 3 years
    tried = {r for b in cs.bills.values() for r in b.catalog_refs}
    ranked = {r.entry.id for r in agenda.rank_catalog(ctx, "D")}
    assert not (ranked & tried)
    assert ctx.llm.count("leader_strategy") == 1
    await run_months(ctx, 2, 2, countries=("D",), executive=False)
    assert ctx.llm.count("leader_strategy") == 1  # once a year


async def test_original_bill_from_strategy_is_drafted_and_compiled():
    def strat(prompt, schema, fb):
        return schema(priorities=[], original_idea="Adjust the pace of occupational licensing", original_levers=["reg_occupational_licensing"])

    ctx, _ = await setup([], FakeLLM({**SIGN, "leader_strategy": strat}))
    await run_months(ctx, 1, 9, countries=("L",), executive=False)
    originals = [b for b in ctx.country("L").bills.values() if not b.catalog_refs and not b.is_budget]
    assert originals
    b = originals[0]
    assert "reg_occupational_licensing" in b.text and 70 <= len(b.text.split()) <= 190
    if b.compiled:
        assert [c.lever_id for c in b.compiled.lever_changes] == ["reg_occupational_licensing"]


async def test_strategy_prompt_uses_shortlist_of_twelve():
    ctx, _ = await setup([])
    await run_months(ctx, 1, 1, countries=("R",), executive=False)
    prompt = next(p for purpose, p in ctx.llm.calls if purpose == "leader_strategy")
    assert prompt.count("\n- ") == 12


# ------------------------------------------------------------------ determinism and 5-year runs
def _fingerprint(ctx):
    out = []
    for c in COUNTRIES:
        cs = ctx.country(c)
        out.append((
            c,
            [(b.id, b.title, b.stage, b.died_reason, len(b.vote_ids), len(b.amendments)) for b in cs.bills.values()],
            [(x.id, x.enacted_month, [(lc.lever_id, lc.to_value) for lc in x.lever_changes]) for x in cs.laws.values()],
            [(p.id, p.votes_cast, round(p.loyalty, 6)) for p in cs.politicians.values()],
        ))
    return out


async def test_same_seed_same_legislature():
    a, ea = make_ctx(seed=21)
    b, eb = make_ctx(seed=21)
    for ctx in (a, b):
        await organize_all(ctx)
        await run_months(ctx, 1, 36)
    assert _fingerprint(a) == _fingerprint(b)
    assert [(e.type, e.country) for e in ea] == [(e.type, e.country) for e in eb]
    other, _ = make_ctx(seed=22)
    await organize_all(other)
    await run_months(other, 1, 36)
    assert _fingerprint(other) != _fingerprint(a)


@pytest.fixture(scope="module")
def five_years():
    async def go():
        ctx, events = make_ctx(seed=4)
        await organize_all(ctx)
        await run_months(ctx, 1, 60)
        return ctx, events

    return asyncio.run(go())


def test_five_years_three_parties(five_years, capsys):
    ctx, events = five_years
    rows = []
    for c in COUNTRIES:
        cs = ctx.country(c)
        per_year = collections.Counter((x.enacted_month - 1) // 12 for x in cs.laws.values() if x.source == "bill")
        for y in range(5):
            assert 2 <= per_year[y] <= 9, (c, y, dict(per_year))
        vetoes = sum(1 for b in cs.bills.values() if any(h.stage == "vetoed" for h in b.history))
        died = [b for b in cs.bills.values() if b.stage == "died"]
        assert died and all(b.died_reason for b in died)
        in_committee = sum(1 for b in died if any(k in b.died_reason for k in ("chair", "committee", "Expired")))
        rows.append((c, sum(per_year.values()), vetoes, len(died), in_committee))
        # every enacted bill has a validated compile
        for b in cs.bills.values():
            if b.stage == "enacted":
                assert b.compiled and not b.compiled.validation_errors and b.compiled.lever_changes
        assert all(v.result in ("passed", "failed") for v in cs.votes.values())
        assert len({h.stage for b in cs.bills.values() for h in b.history}) >= 12
        # most bills do not become law, and committees take the largest share of the deaths
        assert sum(1 for b in cs.bills.values() if b.stage == "enacted") < len(cs.bills) * 0.6
        assert in_committee >= len(died) * 0.4
    assert sum(r[2] for r in rows) >= 1  # vetoes happen somewhere
    with capsys.disabled():
        for c, laws, v, d, ic in rows:
            print(f"party {c}: laws={laws} vetoes={v} died={d} (committee-stage deaths={ic})")


def test_five_years_event_hygiene(five_years):
    ctx, events = five_years
    for e in events:
        if e.type == "law.updated":
            assert e.payload["change"] in ("enacted", "repealed")
    laws = [e for e in events if e.type == "law.updated" and e.payload["change"] == "enacted"]
    assert laws
    # compile validity statistics are tracked and healthy with the fallback model
    assert compiler.compile_validity() > 0.95


def test_static_data_is_untouched():
    assert dataclasses.is_dataclass(STATIC) and len(STATIC.catalog) >= 100


def test_states_value_accepts_ordinary_wording():
    from polsim.legislature.drafting import states_value

    assert states_value("a credit of $3,600 per child", 3600.0)
    assert states_value("set at 4.0 percent", 4.0) and not states_value("set at 40 percent", 4.0)
    assert states_value("a subsidized market for coverage", "subsidized_market")
    assert not states_value("raises the credit", 3600.0)


async def test_draft_that_keeps_leaving_out_a_number_gets_a_schedule():
    """The second draft is kept as written and the planned number is stated in a schedule."""
    from polsim.legislature.drafting import DraftOut, draft_bill

    words = " ".join(["The responsible agency shall carry out this Act and report on its results."] * 8)

    class Retry(FakeLLM):
        async def complete(self, purpose, *, validate=None, fallback=None, **kw):  # noqa: ANN001
            if purpose != "bill_drafting":
                return await super().complete(purpose, validate=validate, fallback=fallback, **kw)
            draft = DraftOut(title="Pay Act", summary="Raises pay.", text=words)
            assert validate(draft) == ["text must state the number 15 for " + STATIC.levers["minimum_wage"].name]
            assert validate(draft) == []
            return draft

    e = entry("t_mw3", [("minimum_wage", "set", 15.0)], domain="minimum_wage")
    ctx, _ = await setup([e], Retry(SIGN))
    bill = add_bill(ctx, "D", "t_mw3")
    await draft_bill(ctx, "D", bill)
    assert bill.title == "Pay Act" and bill.text.startswith(words)
    assert "(minimum_wage) to 15" in bill.text
    out = await compiler.compile_bill(ctx, "D", bill)
    assert out.lever_changes[0].to_value == 15.0


def test_drop_idle_removes_only_entries_that_change_nothing():
    from polsim.contracts.legislation import LeverChange

    def ch(lever_id: str, a: float, b: float) -> LeverChange:
        return LeverChange(lever_id=lever_id, from_value=a, to_value=b)

    want = [ch("minimum_wage", 0, 15)]
    good = ch("minimum_wage", 0, 15)
    assert compiler.drop_idle([good, good, ch("tax_payroll", 5, 5)], want) == [good]
    assert compiler.drop_idle([ch("minimum_wage", 0, 0), good], want) == [good]
    misread = [ch("minimum_wage", 0, 0)]
    assert compiler.validate_changes(compiler.drop_idle(misread, want), want, STATIC)  # still rejected
    two = [good, ch("minimum_wage", 0, 12)]
    assert compiler.validate_changes(compiler.drop_idle(two, want), want, STATIC)  # conflicting numbers still rejected


def test_phase_in_given_as_a_date_uses_the_planned_phase_in():
    from polsim.contracts.legislation import LeverChange

    want = [LeverChange(lever_id="minimum_wage", from_value=0.0, to_value=15.0, phase_in_years=3)]
    out = compiler.CompileOut(changes=[compiler.ChangeOut(lever_id="minimum_wage", to_value=15.0, phase_in_years=2028)])
    ch, errs = compiler.build_changes(out, {"minimum_wage": 0.0}, STATIC, want)
    assert not errs and ch[0].phase_in_years == 3
    assert compiler.build_changes(out, {"minimum_wage": 0.0}, STATIC)[0][0].phase_in_years == 1
