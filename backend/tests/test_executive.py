"""Executive order tests: limits, eligibility, move size, law records, determinism."""

from test_legislature_support import FakeLLM, make_ctx, run_months, set_month, sim_override

from polsim.config import load_static
from polsim.contracts.common import COUNTRIES
from polsim.executive import president
from polsim.legislature.util import year_index

STATIC = load_static()


async def run_years(ctx, years, countries=COUNTRIES):
    await run_months(ctx, 1, years * 12, countries=countries)


def executive_only(ctx, years, countries=COUNTRIES):
    async def go():
        for m in range(1, years * 12 + 1):
            set_month(ctx, m)
            for c in countries:
                await president.run_month(ctx, c)

    return go()


async def test_default_one_order_per_year_with_small_non_tax_moves():
    ctx, events = make_ctx()
    await executive_only(ctx, 5)
    for c in COUNTRIES:
        cs = ctx.country(c)
        per_year: dict[int, int] = {}
        for o in cs.executive_orders.values():
            per_year[year_index(o.month)] = per_year.get(year_index(o.month), 0) + 1
        assert per_year and all(n <= 1 for n in per_year.values())
        assert len(cs.executive_orders) >= 3  # most years have an order
        for o in cs.executive_orders.values():
            law = cs.laws[o.law_id]
            assert law.source == "executive_order" and law.bill_id is None
            assert law.constitutional_tags == ["separation_of_powers"]
            assert law.effective_month == law.enacted_month + 1 and o.president_id == cs.institutions.president_id
            (ch,) = law.lever_changes
            lv = STATIC.levers[ch.lever_id]
            assert lv.domain not in ("taxes", "spending", "government_structure", "monetary")
            assert not ch.lever_id.startswith(("tax_", "spend_")) and "GDP" not in lv.unit and "$" not in lv.unit
            assert 0 < abs(ch.to_value - ch.from_value) <= 0.15 * (lv.max - lv.min) + 1e-9
            assert lv.min <= ch.to_value <= lv.max
    issued = [e for e in events if e.type == "executive_order.issued"]
    assert issued and all(set(e.payload) == {"order", "law"} for e in issued)


async def test_max_orders_per_year_is_configurable():
    ctx, _ = make_ctx(static=sim_override(STATIC))
    sim = {**ctx.static.sim, "executive": {"max_orders_per_year": 2}}
    import dataclasses

    ctx.static = dataclasses.replace(ctx.static, sim=sim)
    await executive_only(ctx, 4, countries=("D",))
    counts: dict[int, int] = {}
    for o in ctx.country("D").executive_orders.values():
        counts[year_index(o.month)] = counts.get(year_index(o.month), 0) + 1
    assert max(counts.values()) == 2 and all(n <= 2 for n in counts.values())
    sim0 = {**ctx.static.sim, "executive": {"max_orders_per_year": 0}}
    ctx2, _ = make_ctx()
    ctx2.static = dataclasses.replace(ctx2.static, sim=sim0)
    await executive_only(ctx2, 3, countries=("L",))
    assert not ctx2.country("L").executive_orders


async def test_no_president_no_orders_and_llm_choice_is_validated():
    ctx, _ = make_ctx()
    ctx.country("R").institutions.president_id = None
    await executive_only(ctx, 2, countries=("R",))
    assert not ctx.country("R").executive_orders

    picks = {"president": lambda prompt, schema, fb: schema(option=99, title="Bad", text="Bad option.")}
    ctx2, _ = make_ctx(llm=FakeLLM(picks))
    await executive_only(ctx2, 3, countries=("D",))
    for o in ctx2.country("D").executive_orders.values():  # an out-of-range choice falls back to the first option
        assert o.title != "Bad"


async def test_llm_chooses_among_options_and_text_is_kept():
    pick = {"president": lambda prompt, schema, fb: schema(option=2, title="Order B", text="The agency shall adjust the setting.")}
    ctx, _ = make_ctx(llm=FakeLLM(pick))
    await executive_only(ctx, 3, countries=("L",))
    orders = list(ctx.country("L").executive_orders.values())
    assert orders and all(o.title == "Order B" and o.text.startswith("The agency") for o in orders)


async def test_orders_are_deterministic_and_do_not_touch_recent_law_levers():
    a, _ = make_ctx(seed=8)
    b, _ = make_ctx(seed=8)
    await executive_only(a, 5)
    await executive_only(b, 5)
    sig = lambda ctx: [  # noqa: E731
        (c, o.month, o.title, [(x.lever_id, x.to_value) for x in ctx.country(c).laws[o.law_id].lever_changes])
        for c in COUNTRIES for o in ctx.country(c).executive_orders.values()
    ]
    assert sig(a) == sig(b)
    levers = [x.lever_id for c in COUNTRIES for o in a.country(c).executive_orders.values() for x in a.country(c).laws[o.law_id].lever_changes]
    assert levers  # and the same lever is not re-ordered within 12 months
    for c in COUNTRIES:
        seen: list[tuple[int, str]] = []
        for o in a.country(c).executive_orders.values():
            lid = a.country(c).laws[o.law_id].lever_changes[0].lever_id
            assert not any(lid == l2 and o.month - m2 < 12 for m2, l2 in seen)
            seen.append((o.month, lid))
