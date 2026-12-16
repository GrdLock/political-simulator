"""Anthropic Messages API with structured outputs and a cached system prompt."""

import json
import os
from typing import Any

from ...contracts.interfaces import HoldRun
from .base import ProviderError, ProviderRequest, ProviderResult


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, cfg: dict[str, Any] | None = None, *, client: Any = None, timeout_s: float = 120.0):
        self._client = client
        self.timeout = timeout_s
        self.effort = "low"
        self.state = "unknown"

    def _api(self) -> Any:
        if self._client is None:
            key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
            if not key:
                self.state = "missing_key"
                raise HoldRun("ANTHROPIC_API_KEY is not set. Add it to .env or the environment, or switch the LLM profile.")
            from anthropic import AsyncAnthropic

            self._client = AsyncAnthropic(api_key=key, timeout=self.timeout)
        return self._client

    async def call(self, req: ProviderRequest) -> ProviderResult:
        import anthropic

        api = self._api()
        try:
            msg = await api.messages.create(
                model=req.model, max_tokens=req.max_tokens,
                system=[{"type": "text", "text": req.system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": req.prompt}],
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": req.schema}},
            )
        except anthropic.AuthenticationError as e:
            self.state = "error"
            raise HoldRun("The Anthropic API rejected the key (401). Fix ANTHROPIC_API_KEY or switch the LLM profile.") from e
        except anthropic.PermissionDeniedError as e:
            self.state = "error"
            raise HoldRun("The Anthropic API key lacks permission for this model. Fix the key or switch the profile.") from e
        except anthropic.BadRequestError as e:
            if "credit balance" in str(e).lower():
                self.state = "error"
                raise HoldRun("The Anthropic account is out of credit. Add credit or switch the LLM profile, then resume.") from e
            raise ProviderError(f"Anthropic rejected the request: {str(e)[:200]}") from e
        except anthropic.APIError as e:
            raise ProviderError(f"Anthropic API error: {type(e).__name__}: {str(e)[:160]}") from e
        stop = getattr(msg, "stop_reason", None)
        if stop == "refusal":
            raise ProviderError("the model refused this request")
        if stop == "max_tokens":
            raise ProviderError("the reply hit the output token cap before finishing the JSON")
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        u = msg.usage
        self.state = "ok"
        data: Any = text
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            pass
        return ProviderResult(
            data=data, input_tokens=int(getattr(u, "input_tokens", 0) or 0) + int(getattr(u, "cache_creation_input_tokens", 0) or 0),
            cached_input_tokens=int(getattr(u, "cache_read_input_tokens", 0) or 0),
            output_tokens=int(getattr(u, "output_tokens", 0) or 0),
        )
