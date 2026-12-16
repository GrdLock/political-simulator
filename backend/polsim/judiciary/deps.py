"""Seams to the legislature package (written in parallel). Lazy so this package imports on its own; tests replace
the functions on this module."""

import importlib
from typing import Any

from ..config import StaticData
from ..contracts.common import CountryId
from ..contracts.interfaces import SimContext
from ..contracts.legislation import LeverChange, Vote


async def hold_vote(ctx: SimContext, c: CountryId, **kwargs: Any) -> Vote:
    mod = importlib.import_module("polsim.legislature.votes")
    return await mod.hold_vote(ctx, c, **kwargs)


def ideology_fit(vector: dict[str, float], changes: list[LeverChange], static: StaticData) -> float:
    """-1..1: how well the lever changes match an ideology vector."""
    mod = importlib.import_module("polsim.legislature.alignment")
    return float(mod.ideology_fit(vector, changes, static))
