"""The mock profile never calls a model: the gateway answers from `fallback()` before reaching a provider."""

from .base import ProviderRequest, ProviderResult


class MockProvider:
    name = "mock"
    state = "unused"

    async def call(self, req: ProviderRequest) -> ProviderResult:  # pragma: no cover - gateway short-circuits
        raise RuntimeError("the mock provider has no model; the gateway uses fallback()")
