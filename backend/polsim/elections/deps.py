"""Seams to packages written in parallel (agents, legislature). Imported lazily so this package loads on its own;
tests replace the functions on this module with fakes."""

import importlib
from typing import Any

from pydantic import BaseModel

from ..contracts.common import CountryId
from ..contracts.interfaces import SimContext


class LocalContest(BaseModel):
    """Used only when agents.citizens.Contest is unavailable."""

    id: str
    office: str
    candidates: dict[str, str]
    parties: dict[str, str] = {}
    ideology: dict[str, dict[str, float]] = {}


def make_contest(
    id: str, office: str, candidates: dict[str, str], parties: dict[str, str] | None = None,
    ideology: dict[str, dict[str, float]] | None = None,
) -> Any:
    """Optional `parties` and `ideology` (key -> value) help the ballot fallback; sent only if Contest accepts them."""
    try:
        cls = importlib.import_module("polsim.agents.citizens").Contest
    except (ImportError, AttributeError):
        cls = LocalContest
    try:
        return cls(id=id, office=office, candidates=candidates, parties=parties or {}, ideology=ideology or {})
    except Exception:  # noqa: BLE001 - an older Contest without the optional fields
        return cls(id=id, office=office, candidates=candidates)


async def cast_ballots(ctx: SimContext, c: CountryId, contests: list[Any]) -> dict[str, dict[str, str]]:
    """contest id -> citizen id -> candidate key."""
    mod = importlib.import_module("polsim.agents.citizens")
    return await mod.cast_ballots(ctx, c, contests)

