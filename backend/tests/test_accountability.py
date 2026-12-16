"""Voters hold the party in power responsible, whichever party that is, and react more to a poor record than to a good one."""

import numpy as np
import pytest
from test_elections_support import Harness, install

from polsim.agents import citizens
from polsim.agents import prompts as P
from polsim.contracts.common import COUNTRIES
from polsim.elections.electorate import Candidate, coordinate, general_shares, verdict
from polsim.population.parties import governing_party


async def test_credit_and_blame_follow_the_president(monkeypatch) -> None:
    h = Harness(open_mode=True)
    install(h, monkeypatch)
    await h.setup()
    ctx = h.ctx
    for c in COUNTRIES:
        cs = h.world.countries[c]
        assert governing_party(cs) == c
        other = next(p for p in ("R", "D", "L") if p != c)
        cs.politicians[cs.institutions.president_id or ""].party = other  # type: ignore[assignment]
        assert governing_party(cs) == other
        assert citizens._governing_name(ctx, c) == ctx.static.sim["countries"][other]["party_name"]
        cit = next(iter(cs.citizens.values()), None)
        if cit is not None:
            cit.party_id = other  # type: ignore[assignment]
            assert P.relation(cit, governing_party(cs)) == "same party as the governing party"
        cs.institutions.president_id = None
        assert governing_party(cs) == c


def test_poor_records_count_more_than_good_ones() -> None:
    assert verdict(-0.2) == -0.2 and verdict(0.0) == 0.0
    assert verdict(0.2) == pytest.approx(0.6) and verdict(0.9) == 1.0


def test_protest_votes_gather_behind_the_stronger_challenger() -> None:
    s = {"g": 0.42, "a": 0.31, "b": 0.27}
    assert coordinate(s, "g", -0.5) == s and coordinate(s, None, 0.8) == s
    out = coordinate(s, "g", 0.8)
    assert out["g"] == 0.42 and out["a"] > out["g"] > out["b"]
    assert sum(out.values()) == pytest.approx(1.0)


@pytest.mark.parametrize("gov", ["R", "D", "L"])
def test_same_penalty_for_every_party(gov: str) -> None:
    def share(g: str, mood: float) -> float:
        cands = [Candidate(key=p, name=p, party=p, faction=p, age=50, ideology={}, ambition=0.5, approval=50.0) for p in (g, *(x for x in "RDL" if x != g))]
        lean = {p: 0.5 if p == g else 0.17 for p in "RDL"} | {"I": 0.16}
        return general_shares(cands, lean, g, mood, {}, np.random.default_rng(1))[g]

    assert share(gov, 0.8) == pytest.approx(share("R", 0.8)) and share(gov, 0.8) < share(gov, 0.0) - 0.1
