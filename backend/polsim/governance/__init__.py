"""Per-country month loop. `make_governance` imports lazily so a missing implementation only fails when used."""

from ..contracts.interfaces import Governance


def make_governance(kind: str) -> Governance:
    if kind == "scripted":
        from .scripted import ScriptedGovernance

        return ScriptedGovernance()
    from .agents import AgentGovernance  # type: ignore[import-not-found]

    return AgentGovernance()
