from typing import Literal

from pydantic import Field, model_validator

from .common import Contract, Domain, LeverValue


class PolicyLever(Contract):
    id: str
    name: str
    domain: Domain
    type: Literal["continuous", "categorical", "boolean"]
    unit: str = ""
    min: float | None = None
    max: float | None = None
    allowed_values: list[str] | None = None
    baseline_value: LeverValue
    description: str
    ideology: dict[str, float] = Field(default_factory=dict)
    """Axis loadings of RAISING the lever from min to max (or switching it on)."""
    value_ideology: dict[str, dict[str, float]] | None = None
    """Categorical levers: axis loadings for each allowed value."""
    connected_only: bool = False
    """Exists only in the `connected` world mode; frozen at baseline and hidden otherwise."""

    @model_validator(mode="after")
    def _check(self) -> "PolicyLever":
        if self.type == "continuous" and (self.min is None or self.max is None):
            raise ValueError(f"{self.id}: continuous lever needs min/max")
        if self.type == "categorical" and not self.allowed_values:
            raise ValueError(f"{self.id}: categorical lever needs allowed_values")
        return self

    def validate_value(self, value: LeverValue) -> str | None:
        """Return an error string, or None if the value is legal for this lever."""
        if self.type == "boolean":
            return None if isinstance(value, bool) else f"{self.id}: expected true/false, got {value!r}"
        if self.type == "categorical":
            ok = isinstance(value, str) and value in (self.allowed_values or [])
            return None if ok else f"{self.id}: {value!r} not in {self.allowed_values}"
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"{self.id}: expected a number, got {value!r}"
        assert self.min is not None and self.max is not None
        if not self.min <= value <= self.max:
            return f"{self.id}: {value} outside [{self.min}, {self.max}]"
        return None


class CatalogLeverChange(Contract):
    lever_id: str
    op: Literal["set", "add"] = "set"
    """set: move the lever to `value`. add: change it by `value` (continuous only; clamped to bounds)."""
    value: LeverValue
    phase_in_years: float = Field(default=1.0, ge=0, le=10)


class ExpectedEffect(Contract):
    metric: str
    direction: Literal["up", "down", "mixed", "none"]
    magnitude_range: tuple[float, float]
    """In the metric's own unit, steady state, (low, high)."""
    lag_years: float
    source: str


class PartySupport(Contract):
    R: float = Field(ge=0, le=1)
    D: float = Field(ge=0, le=1)
    L: float = Field(ge=0, le=1)


class SupportSource(Contract):
    title: str
    url: str = ""
    note: str = ""


class PolicyCatalogEntry(Contract):
    id: str
    name: str
    description: str
    domain: Domain
    lever_changes: list[CatalogLeverChange] = Field(min_length=1)
    party_support: PartySupport
    faction_support: dict[str, float]
    support_sources: list[SupportSource] = Field(min_length=1)
    expected_effects: list[ExpectedEffect] = Field(default_factory=list)
    constitutional_tags: list[str] = Field(default_factory=list)


class Parameter(Contract):
    """One outcome-engine parameter. `low`/`high` are the plausible range used by sensitivity mode."""

    id: str
    value: float
    low: float
    high: float
    unit: str = ""
    source: str
    notes: str = ""

    @model_validator(mode="after")
    def _check(self) -> "Parameter":
        if not self.low <= self.value <= self.high:
            raise ValueError(f"{self.id}: need low <= value <= high")
        return self
