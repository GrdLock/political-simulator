"""Catalog entry -> concrete lever changes. Shared by scripted governance and the legislature's bill compiler."""

from collections.abc import Mapping
from typing import TYPE_CHECKING

from ..contracts.common import LeverValue
from ..contracts.legislation import LeverChange
from ..contracts.policy import PolicyCatalogEntry

if TYPE_CHECKING:
    from ..config import StaticData

EPS = 1e-9


def _differs(a: LeverValue, b: LeverValue) -> bool:
    if isinstance(a, (bool, str)) or isinstance(b, (bool, str)):
        return a != b
    return abs(float(a) - float(b)) > EPS


def compile_catalog_changes(
    entry: PolicyCatalogEntry, current_levers: Mapping[str, LeverValue], static: "StaticData"
) -> list[LeverChange]:
    """Apply each catalog operation to `current_levers`. `set` moves to the value, `add` offsets a continuous lever;
    results are clamped to the lever's bounds. Operations that are illegal for the lever or would change nothing are
    dropped, so an empty list means the bill is a no-op right now."""
    out: list[LeverChange] = []
    working: dict[str, LeverValue] = dict(current_levers)
    for op in entry.lever_changes:
        lever = static.levers.get(op.lever_id)
        if lever is None or op.lever_id not in working:
            continue
        cur = working[op.lever_id]
        target: LeverValue
        if lever.type == "continuous":
            if isinstance(op.value, (bool, str)) or isinstance(cur, (bool, str)):
                continue
            assert lever.min is not None and lever.max is not None
            raw = float(op.value) if op.op == "set" else float(cur) + float(op.value)
            target = min(lever.max, max(lever.min, raw))
        else:
            if op.op == "add" or lever.validate_value(op.value) is not None:
                continue
            target = op.value
        if not _differs(cur, target):
            continue
        out.append(
            LeverChange(
                lever_id=op.lever_id, from_value=cur, to_value=target, phase_in_years=op.phase_in_years
            )
        )
        working[op.lever_id] = target
    return out
