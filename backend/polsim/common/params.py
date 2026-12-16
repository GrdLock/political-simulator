from collections.abc import Iterable
from typing import Literal

from ..contracts.policy import Parameter


class ParamSet:
    def __init__(self, params: Iterable[Parameter], sensitivity: Literal["none", "low", "high"] = "none"):
        attr = {"none": "value", "low": "low", "high": "high"}[sensitivity]
        self.definitions = {p.id: p for p in params}
        self._v: dict[str, float] = {p.id: float(getattr(p, attr)) for p in self.definitions.values()}

    def __getitem__(self, key: str) -> float:
        return self._v[key]

    def __contains__(self, key: str) -> bool:
        return key in self._v
