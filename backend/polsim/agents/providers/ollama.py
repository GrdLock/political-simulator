"""Ollama over HTTP (/api/chat) with schema-constrained decoding."""

import asyncio
import hashlib
import json
import os
import time
from typing import Any

import httpx

from ...contracts.interfaces import HoldRun
from .base import ProviderError, ProviderRequest, ProviderResult

LOW_TEMPERATURE = {"bill_compiler", "citizen_vote", "poll_response", "legislator_vote"}


def temperature_for(purpose: str) -> float:
    return 0.2 if purpose in LOW_TEMPERATURE else 0.7


def seed_for(system: str, prompt: str) -> int:
    """Deterministic per prompt, so rerunning the same simulation reproduces the same answers."""
    return int.from_bytes(hashlib.sha256(f"{system}\x00{prompt}".encode()).digest()[:4], "big") & 0x7FFFFFFF


def gpu_limit(cfg: dict[str, Any]) -> float:
    """Share of the time the AI may keep the graphics card busy, 10-100%. POLSIM_GPU_LIMIT overrides the config file."""
    raw = os.environ.get("POLSIM_GPU_LIMIT", "").strip() or cfg.get("gpu_limit_percent", 100)
    try:
        return min(100.0, max(10.0, float(raw)))
    except ValueError:
        raise ValueError(f"POLSIM_GPU_LIMIT must be a number from 10 to 100, got {raw!r}") from None


class OllamaProvider:
    name = "ollama"

    def __init__(
        self, cfg: dict[str, Any] | None = None, *, host: str | None = None, client: httpx.AsyncClient | None = None,
        unreachable_retry_s: float = 20.0, retry_every_s: float = 2.0,
    ):
        cfg = cfg or {}
        self.host = (host or os.environ.get("OLLAMA_HOST") or "http://localhost:11434").rstrip("/")
        if not self.host.startswith("http"):
            self.host = f"http://{self.host}"
        self.num_ctx = int(cfg.get("num_ctx", 8192))
        self.keep_alive = str(cfg.get("keep_alive", "30m"))
        self.think = bool(cfg.get("think", False))
        self.timeout = float(cfg.get("timeout_s", 120))
        self.gpu_limit = gpu_limit(cfg)
        self._turn = asyncio.Lock()
        self._client = client
        self.unreachable_retry_s = unreachable_retry_s
        self.retry_every_s = retry_every_s
        self.state = "unknown"

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(self.timeout, connect=5.0))
        return self._client

    def payload(self, req: ProviderRequest) -> dict[str, Any]:
        return {
            "model": req.model, "stream": False, "think": self.think, "keep_alive": self.keep_alive,
            "format": req.schema,
            "messages": [{"role": "system", "content": req.system}, {"role": "user", "content": req.prompt}],
            "options": {
                "num_ctx": self.num_ctx, "num_predict": req.max_tokens, "temperature": temperature_for(req.purpose),
                "seed": seed_for(req.system, req.prompt),
            },
        }

    async def call(self, req: ProviderRequest) -> ProviderResult:
        """Below a 100% limit, calls run one at a time and the card rests after each one."""
        if self.gpu_limit >= 100:
            return await self._call(req)
        async with self._turn:
            t0 = time.monotonic()
            try:
                return await self._call(req)
            finally:
                await asyncio.sleep((time.monotonic() - t0) * (100.0 / self.gpu_limit - 1.0))

    async def _call(self, req: ProviderRequest) -> ProviderResult:
        body = self.payload(req)
        waited = 0.0
        while True:
            try:
                r = await self._http().post(f"{self.host}/api/chat", json=body)
                break
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                if waited >= self.unreachable_retry_s:
                    self.state = "unreachable"
                    raise HoldRun(
                        f"Ollama is not reachable at {self.host}. Start the Ollama app (or run `ollama serve`), "
                        "then resume. The local profile has no cheaper fallback."
                    ) from e
                await asyncio.sleep(self.retry_every_s)
                waited += self.retry_every_s
            except httpx.TimeoutException as e:
                raise ProviderError(f"Ollama timed out after {self.timeout:.0f}s") from e
            except httpx.HTTPError as e:
                raise ProviderError(f"Ollama transport error: {type(e).__name__}") from e
        if r.status_code == 404:
            self.state = "model_missing"
            raise HoldRun(
                f"Ollama has no model '{req.model}'. Run `ollama pull {req.model}` (or change `models.local` in "
                "config/models.yaml), then resume."
            )
        if r.status_code >= 400:
            raise ProviderError(f"Ollama HTTP {r.status_code}: {r.text[:200]}")
        try:
            j = r.json()
        except json.JSONDecodeError as e:
            raise ProviderError("Ollama returned a non-JSON body") from e
        self.state = "ok"
        if j.get("done_reason") == "length":
            raise ProviderError("Ollama stopped at the output token cap before finishing the JSON")
        msg = j.get("message") or {}
        return ProviderResult(
            data=msg.get("content") or "", input_tokens=int(j.get("prompt_eval_count") or 0),
            output_tokens=int(j.get("eval_count") or 0), cost_usd=0.0,
        )
