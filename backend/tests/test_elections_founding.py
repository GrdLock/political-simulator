from test_elections_support import Harness, seated

from polsim.contracts.common import COUNTRIES
from polsim.contracts.world import WorldState


async def test_founding_parity_and_structure():
    h = Harness()
    await h.setup()
    cfg = h.world.run_config
    ref = h.world.countries["R"]
    for c in COUNTRIES:
        cs = h.world.countries[c]
        assert len(seated(cs, "representative")) == cfg.house_size
        assert len(seated(cs, "senator")) == cfg.senate_size
        assert len(seated(cs, "president")) == 1 and len(seated(cs, "vice_president")) == 1
        assert cs.institutions.president_id and cs.institutions.vice_president_id
        def place(p):
            return p.district_profile.model_dump(exclude={"lean"})

        assert all(p.district_profile.lean[c] == 1.0 for p in seated(cs, "representative"))
        # same districts, names, ages, interests everywhere; only party/faction/ideology differ
        assert [(place(p), p.name, p.age, p.ambition, p.interests) for p in seated(cs, "representative")] == [
            (place(p), p.name, p.age, p.ambition, p.interests) for p in seated(ref, "representative")
        ]
        assert [(place(p), p.name, p.age, p.senate_class) for p in seated(cs, "senator")] == [
            (place(p), p.name, p.age, p.senate_class) for p in seated(ref, "senator")
        ]
        assert all(p.party == c for p in cs.politicians.values())
        assert all(h.static.factions[p.faction].party == c for p in cs.politicians.values())
        assert sum(cs.factions_balance.values()) == cfg.house_size + cfg.senate_size
    assert {p.party for p in h.world.countries["D"].politicians.values()} == {"D"}


async def test_factions_follow_initial_share_and_district_profile():
    h = Harness()
    await h.setup()
    cs = h.world.countries["R"]
    reps = seated(cs, "representative")
    for f in (f for f in h.static.factions.values() if f.party == "R"):
        n = sum(1 for p in reps if p.faction == f.id)
        assert abs(n - f.initial_share * len(reps)) <= 1.01
    rural = lambda ids: sum(1 - p.district_profile.urban_share for p in reps if p.faction in ids) / max(  # noqa: E731
        1, sum(1 for p in reps if p.faction in ids))
    assert rural({"R_SOC"}) > rural({"R_BIZ", "R_FISC"})  # social conservatives sit in more rural districts
    d = h.world.countries["D"]
    prog = [p for p in seated(d, "representative") if p.faction == "D_PROG"]
    assert prog and all(p.ideology_vector["market"] < 0 for p in prog)


async def test_senate_classes_and_terms_staggered():
    h = Harness()
    await h.setup()
    cs = h.world.countries["D"]
    sen = seated(cs, "senator")
    classes = {k: [p for p in sen if p.senate_class == k] for k in (1, 2, 3)}
    assert {len(v) for v in classes.values()} == {len(sen) // 3}
    assert {p.term_ends_month for p in classes[1]} == {24}
    assert {p.term_ends_month for p in classes[2]} == {48}
    assert {p.term_ends_month for p in classes[3]} == {72}
    assert {p.term_ends_month for p in seated(cs, "representative")} == {24}
    assert cs.politicians[cs.institutions.president_id or ""].term_ends_month == 48  # type: ignore[index]


async def test_founding_is_deterministic_and_json_safe():
    a, b = Harness(), Harness()
    await a.setup()
    await b.setup()
    assert a.world.model_dump_json() == b.world.model_dump_json()
    again = WorldState.model_validate_json(a.world.model_dump_json())
    assert again.countries["L"].politicians == a.world.countries["L"].politicians
    assert [e.type for e in a.events if e.country == "R"] == ["politicians.updated", "institutions.updated", "headline"]
