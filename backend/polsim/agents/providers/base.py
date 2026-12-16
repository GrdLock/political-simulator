"""Provider contract shared by the gateway and the four providers."""

from dataclasses import dataclass
from typing import Any, Protocol


class ProviderError(Exception):
    """A failed attempt that may succeed on retry (timeout, refusal, truncated output, bad reply). Not a HoldRun."""


@dataclass
class ProviderRequest:
    purpose: str
    model: str
    system: str
    prompt: str
    schema: dict[str, Any]
    """Strict JSON schema (agents.schema.strict_schema)."""
    max_tokens: int = 1200


@dataclass
class ProviderResult:
    data: Any
    """Decoded JSON when the provider returned structured output, else the raw text."""
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    """Provider-reported cost; None lets the gateway price the tokens from models.yaml."""


class Provider(Protocol):
    name: str
    state: str
    """Value for the matching LLMStatus field ('ok', 'unreachable', ...). 'unknown' before first use."""

    async def call(self, req: ProviderRequest) -> ProviderResult: ...
