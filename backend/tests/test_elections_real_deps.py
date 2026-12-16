"""Smoke test with the real agents.citizens.cast_ballots and legislature.votes.hold_vote (fakes only for the LLM)."""

from test_elections_support import Harness, justices_active, run_months

from polsim.contracts.common import COUNTRIES


async def test_four_years_with_real_ballots_and_confirmations():
    h = Harness()
    await h.setup()
    await run_months(h, 12 * 4 + 1, laws_every=4)
    for c in COUNTRIES:
        cs = h.world.countries[c]
        assert len(justices_active(cs)) == 9
        assert {e.kind for e in cs.elections} == {"house", "senate", "president"}
        pres = cs.politicians[cs.institutions.president_id or ""]
        assert pres.role == "president" and pres.term_ends_month == 96
    assert h.of("vote.held", "R")
