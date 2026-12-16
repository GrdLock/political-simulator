"""Effective lever values as a pure function of baseline + laws + month. Makes counterfactuals trivial: drop a law."""

from collections.abc import Iterable, Mapping

from ..contracts.common import LeverValue
from ..contracts.legislation import Law


def effective_levers(baseline: Mapping[str, LeverValue], laws: Iterable[Law], month: int) -> dict[str, LeverValue]:
    """Apply laws in order of effect. Continuous levers phase in linearly from whatever value they had when the
    later law took effect; categorical/boolean levers switch at the end of their phase-in. Struck or repealed laws
    stop applying from their end month."""
    out: dict[str, LeverValue] = dict(baseline)
    for law in sorted(laws, key=lambda x: (x.effective_month, x.enacted_month, x.id)):
        if month < law.effective_month or (law.ended_month is not None and month >= law.ended_month):
            continue
        for ch in law.lever_changes:
            if ch.struck_month is not None and month >= ch.struck_month:
                continue
            span = ch.phase_in_years * 12
            progress = 1.0 if span <= 0 else min(1.0, (month - law.effective_month + 1) / span)
            cur, to = out[ch.lever_id], ch.to_value
            if isinstance(to, (bool, str)) or isinstance(cur, (bool, str)):
                if progress >= 1.0:
                    out[ch.lever_id] = to
            else:
                out[ch.lever_id] = cur + progress * (to - cur)
    return out
