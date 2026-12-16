import json
import re

from test_agents_support import FakeProvider, gateway, make_ctx, persona

from polsim.agents import citizens as cz
from polsim.agents import prompts as P
from polsim.agents.politician_card import card
from polsim.contracts.common import COUNTRIES
from polsim.contracts.people import LifeEvent


def mock_ctx(**kw):
    return make_ctx(gateway("mock"), **kw)


async def test_no_calls_outside_calendar_months():
    ctx, events = mock_ctx(month=1)
    for c in COUNTRIES:
        await cz.run_month(ctx, c)
    assert events == []


async def test_discussion_month_posts_events_and_memory():
    ctx, events = mock_ctx(month=3)
    before = dict(ctx.country("R").metrics)
    await cz.run_month(ctx, "R")
    cs = ctx.country("R")
    posts = [p for t, p, _ in events if t == "citizen.post"]
    assert len(posts) == 24 == len(cs.posts)  # 4 groups x 6 (all 24 personas)
    assert len({p["post"].text for p in posts}) > 6, "fallback posts must be varied, not one template"
    assert {p["post"].channel for p in posts} == {"town_hall", "social_feed"}
    assert len({p["post"].id for p in posts}) == 24
    upd = [p for t, p, _ in events if t == "citizens.updated"]
    assert len(upd) == 1
    for cit in cs.citizens.values():
        assert "Recent:" in cit.memory_summary and len(cit.memory_summary) <= cz.MEMORY_MAX_CHARS
    assert cs.metrics == before, "persona output must never touch metrics"


async def test_poll_month_updates_personas_and_emits():
    ctx, events = mock_ctx(month=3)
    await cz.run_month(ctx, "D")
    cs = ctx.country("D")
    polls = [p["poll"] for t, p, _ in events if t == "poll.result"]
    assert len(polls) == 1 and polls[0].sample_size == 8 and len(cs.polls) == 1  # a third of 24
    assert 0 <= polls[0].approval <= 100 and polls[0].top_issues and "D-bill-0001" in polls[0].bill_support
    polled = [c for c in cs.citizens.values() if c.opinion_history]
    assert len(polled) == 8
    assert all("D-bill-0001" in c.stance_on_bills for c in polled)
    assert all(c.opinion_history[0].month == 3 and 1 <= len(c.opinion_history[0].top_issues) <= 3 for c in polled)


async def test_poll_rotates_through_thirds():
    seen = []
    for month in (3, 6, 9, 12):
        ctx, _ = mock_ctx(month=month)
        await cz.run_month(ctx, "R")
        seen.append({i for i, c in ctx.country("R").citizens.items() if c.opinion_history})
    assert seen[0] != seen[1] != seen[2] and seen[0] != seen[2]
    assert len(set.union(*seen[:3])) == 24


def test_fallback_approval_is_behavioural():
    ctx, _ = mock_ctx()
    cs, st = ctx.country("R"), ctx.static
    base = persona("R", 2).model_copy(update={"party_id": "R"})  # no life events when i % 3 == 2
    t0 = cz.approval_target(st, cs, base, 3, "R")
    base.party_id = "D"
    assert cz.approval_target(st, cs, base, 3, "R") < t0  # opposition party sits lower than the governing party
    base.party_id = "R"
    hurt = base.model_copy(update={"life_feed": [LifeEvent(month=3, text="x", impact=-1.0)]})
    helped = base.model_copy(update={"life_feed": [LifeEvent(month=3, text="x", impact=1.0)]})
    assert cz.approval_target(st, cs, hurt, 3, "R") < t0 < cz.approval_target(st, cs, helped, 3, "R")
    cs.metrics["unemployment"] += 4
    assert cz.approval_target(st, cs, base, 3, "R") < t0
    # symmetric: the governing party changes which side gets the bump
    i_gov = cz.approval_target(st, cs, base.model_copy(update={"party_id": "L"}), 3, "L")
    i_opp = cz.approval_target(st, cs, base.model_copy(update={"party_id": "L"}), 3, "R")
    assert i_gov > i_opp


def test_fallback_stance_follows_party_support():
    ctx, _ = mock_ctx()
    b = next(iter(ctx.country("R").bills.values()))
    sup = {lean: cz.fallback_stance(ctx.static, b, persona("R", i)) for i, lean in enumerate(["R", "D", "L", "I"])}
    entry = ctx.static.catalog["test-0"].party_support
    assert (sup["R"] > 0) == (entry.R > 0.5) and (sup["D"] > 0) == (entry.D > 0.5)
    assert all(-2 <= v <= 2 for v in sup.values())


def test_memory_summary_is_rolling_and_capped():
    c = persona("R", 1)
    for m in range(1, 40):
        cz.update_memory(c, m, "said '" + "word " * 30 + "'")
    base, _, tail = c.memory_summary.partition(" Recent: ")
    assert base.startswith("26-year-old") and len(c.memory_summary) <= cz.MEMORY_MAX_CHARS
    assert len(tail.split(" | ")) <= cz.MEMORY_ENTRIES and "m39" in tail and "m1:" not in tail


async def test_llm_output_is_used_when_valid_and_repaired_when_not():
    seen = []

    def reply(req):
        seen.append(req)
        tags = re.findall(r"^(P\d+):", req.prompt, re.M)
        if req.purpose == "poll_response":
            return {"answers": [{"id": t, "approval": f"{40 + i * 5}%", "issue": "taxes", "bill_1": 2, "bill_2": 0, "bill_3": 0}
                                for i, t in enumerate(tags)]}
        if len(seen) == 1:
            return {"posts": []}  # first attempt invalid: ids missing
        return {"posts": [{"id": t, "text": f"Post number {t} about my week.", "sentiment": "0.5", "topic": "jobs_wages"} for t in tags]}

    prov = FakeProvider(reply)
    ctx, events = make_ctx(gateway("local", providers={"ollama": prov}), month=3)
    await cz.run_month(ctx, "R")
    cs = ctx.country("R")
    assert any("missing ids" in r.prompt for r in prov.calls)
    assert all(p.text.startswith("Post number P") for p in cs.posts) and cs.posts[0].topic == "jobs and wages"
    polled = [c for c in cs.citizens.values() if c.opinion_history]
    assert {c.approval for c in polled} <= {40.0 + 5 * i for i in range(10)}
    assert cs.polls[0].top_issues[0][0] == "taxes"


async def test_group_size_and_batching_follow_config():
    prov = FakeProvider(lambda r: "{}")
    ctx, _ = make_ctx(gateway("local", providers={"ollama": prov}), month=6)  # poll only
    await cz.run_month(ctx, "R")
    polls = [r for r in prov.calls if r.purpose == "poll_response"]
    # 8 polled personas, batch size 10 -> one batch (first try + 2 repairs); fallback used since replies are invalid
    assert len(polls) == 3 and not [r for r in prov.calls if r.purpose == "citizen_chatter"]
    assert len(ctx.country("R").polls) == 1


async def test_cast_ballots_mock_and_scripted():
    ctx, _ = mock_ctx()
    contest = cz.Contest(id="R-pres", office="President", candidates={"a": "Candidate A", "b": "Candidate B"},
                         parties={"a": "R", "b": "D"})
    out = await cz.cast_ballots(ctx, "R", [contest])
    votes = out["R-pres"]
    assert len(votes) == 24 and set(votes.values()) <= {"a", "b"} and len(set(votes.values())) == 2
    by_lean = {lean: [v for i, v in votes.items() if ctx.country("R").citizens[i].party_id == lean] for lean in "RD"}
    assert by_lean["R"].count("a") > by_lean["R"].count("b") and by_lean["D"].count("b") > by_lean["D"].count("a")
    again = await cz.cast_ballots(ctx, "R", [contest])
    assert again == out

    def reply(req):
        tags = re.findall(r"^(P\d+):", req.prompt, re.M)
        return {"votes": [{"id": t, "choice": "A"} for t in tags]}

    ctx2, _ = make_ctx(gateway("local", providers={"ollama": FakeProvider(reply)}))
    out2 = await cz.cast_ballots(ctx2, "R", [contest])
    assert len(out2["R-pres"]) == 24 and set(out2["R-pres"].values()) <= {"a", "b"}


def _norm(text: str) -> str:
    """Strip fields that legitimately depend on the governing party: ids, party relation, anchor and last rating."""
    text = re.sub(r"\b[RDL]-(\w+)-", r"<C>-\1-", text)
    text = re.sub(r"\((same party as|different party from) the governing party\)", "(<REL>)", text)
    return re.sub(r"(anchor|last approval) rating( given)?: \d+", r"<\1>", text)


async def test_templates_identical_across_countries_except_party_and_persona_fields():
    prompts: dict[str, list[tuple[str, str, str]]] = {}
    for c in COUNTRIES:
        log: list[tuple[str, str, str]] = []

        def reply(req, log=log):
            log.append((req.purpose, req.system, req.prompt))
            return "{}"

        ctx, _ = make_ctx(gateway("local", providers={"ollama": FakeProvider(reply)}), month=3)
        await cz.run_month(ctx, c)
        ctx, _ = make_ctx(gateway("local", providers={"ollama": FakeProvider(reply)}), month=3)  # fresh personas for ballots
        await cz.cast_ballots(ctx, c, [cz.Contest(id="x", office="President", candidates={"a": "A", "b": "B"})])
        names = {"R": "Republicans", "D": "Democrats", "L": "Libertarians"}
        prompts[c] = sorted((p, s.replace(names[c], "<PARTY>"), _norm(u)) for p, s, u in log)
    assert prompts["R"] == prompts["D"] == prompts["L"] and len(prompts["R"]) >= 3
    for _p, system, user in prompts["R"]:
        assert "<PARTY>" in system
        low = (system + user).lower()
        assert not re.search(r"\b(wise|foolish|radical|extremist|corrupt|dangerous|evil|reckless)\b", low)


def test_prompts_name_both_issue_ids_and_party():
    s = P.system_for(P.CHATTER_SYSTEM, "Libertarians", issues=", ".join(P.issue_ids()))
    assert "Libertarians" in s and "jobs_wages" in s and "{" not in s
    assert P.issue_label("health_care") == "health care costs and coverage"


def test_politician_card_is_compact():
    from polsim.contracts.people import DistrictProfile, Politician

    p = Politician(
        id="R-pol-1", country="R", name="Dana Reyes", role="representative", party="R", faction="R_FISC",
        district_profile=DistrictProfile(name="Fox Valley", region=1, urban_share=0.62, median_income=58000, senior_share=0.2,
                                         lean={"R": 0.4, "D": 0.4, "L": 0.1, "I": 0.1}),
        ideology_vector={"market": 0.8, "austerity": 0.9}, ambition=0.6, approval=55, age=54, interests=["small business"],
    )
    s = card(p)
    assert "Dana Reyes" in s and "R_FISC" in s and "markets +0.8" in s and len(s) < 420 and "\n" not in s
    assert "Fiscal Hawks" in card(p, __import__("polsim.config", fromlist=["load_static"]).load_static())
    json.dumps(s)


def test_persona_line_has_party_relation_views_and_anchor():
    c = persona("R", 1)  # lean D, market -0.3 -> exactly at threshold
    line = P.persona_line(c, "P1", governing="R", anchor=37.0)
    assert "different party from the governing party" in line and "anchor rating: 35" in line
    assert "more government intervention" in line
    flipped = c.model_copy(update={"ideology_vector": {"market": 0.5}})
    assert "less government intervention" in P.persona_line(flipped, "P1")
    assert "independent" in P.relation(c.model_copy(update={"party_id": "I"}), "R")
