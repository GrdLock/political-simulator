"""One country's politics for one month, in a fixed order that is the same for every country."""

from collections.abc import Awaitable, Callable

from ..agents import citizens
from ..contracts.common import CountryId
from ..contracts.interfaces import SimContext
from ..elections import founding, run, switching, terms
from ..executive import president
from ..judiciary import court
from ..legislature import congress, organize

Step = Callable[[SimContext, CountryId], Awaitable[None]]


class AgentGovernance:
    async def setup(self, ctx: SimContext, country: CountryId) -> None:
        await founding.seat_government(ctx, country)
        await organize.organize_congress(ctx, country)

    async def run_month(self, ctx: SimContext, country: CountryId) -> None:
        moy = (ctx.month - 1) % 12 + 1
        year = (ctx.month - 1) // 12 + 1
        calendar = ctx.static.sim["calendar"]
        steps: list[Step] = []
        if moy == calendar["inauguration_month"] and year > 1:
            steps.append(terms.begin_terms)
            if ctx.config.world_mode == "connected":
                steps.append(switching.run_year)
            if year % 2 == 1:
                steps.append(organize.organize_congress)
        steps += [court.run_month, congress.run_month, president.run_month, citizens.run_month]
        steps.append(run.run_elections)  # checks the calendar itself; also applies scandal fallout monthly
        for step in steps:
            await step(ctx, country)
