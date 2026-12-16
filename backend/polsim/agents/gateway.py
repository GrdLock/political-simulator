"""LLM gateway: profile -> tier -> provider routing, validation with repair, fallback, budget and status."""

import asyncio
import logging
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError

from ..config import StaticData
from ..contracts.common import CountryId
from ..contracts.events import LLMCallRecord, LLMStatus, ModelUsage
from ..contracts.interfaces import HoldRun, Purpose
from .providers import (
    AnthropicProvider,
    ClaudeCliProvider,
    MockProvider,
    OllamaProvider,
    Provider,
    ProviderError,
    ProviderRequest,
    ProviderResult,
)
from .schema import parse_output, strict_schema

log = logging.getLogger("polsim.agents")
MAX_RETRIES = 2
DEFAULT_MAX_TOKENS = 1200
_STATUS_FIELD = {"ollama": "ollama", "claude_cli": "claude_cli", "anthropic": "anthropic_api"}


class Gateway:
    def __init__(
        self, static: StaticData, profile: str, on_call: Callable[[LLMCallRecord], None] | None = None, *,
        providers: dict[str, Provider] | None = None,
    ):
        self.static = static
        self.models: dict[str, Any] = static.models
        self.on_call = on_call
        self._providers: dict[str, Provider] = dict(providers or {})
        conc = self.models.get("concurrency", {})
        self._sems = {k: asyncio.Semaphore(int(v)) for k, v in conc.items()}
        self._usage: dict[tuple[str, str], ModelUsage] = {}
        self._cli_calls = 0
        self._in_flight = 0
        self._queued = 0
        self._warned = False
        self._warnings: list[str] = []
        self.profile = ""
        self.set_profile(profile)

    # ------------------------------------------------------------ configuration
    def set_profile(self, profile: str) -> None:
        """Switch routes live (the next call uses them). Totals are kept."""
        if profile not in self.models["profiles"]:
            raise ValueError(f"unknown LLM profile '{profile}'")
        self.profile = profile

    def seed_totals(self, records: Iterable[LLMCallRecord]) -> None:
        """Rebuild spend and call counts from stored call records (after loading a saved run)."""
        self._usage.clear()
        self._cli_calls = 0
        self._warned = False
        self._warnings = []
        for r in records:
            self._add_usage(r.provider, r.model, r.input_tokens, r.cached_input_tokens, r.output_tokens, r.usd_equivalent, r.ok)
        self._check_warn()

    def route(self, purpose: str) -> tuple[str, str, str]:
        """-> (tier, provider name, model id) for this purpose under the current profile."""
        tier = self.models["tiers"][purpose]
        provider = self.models["profiles"][self.profile][tier]
        model = self.models["models"]["local"] if provider == "ollama" else self.models["models"][tier]
        return tier, provider, str(model)

    def _provider(self, name: str) -> Provider:
        p = self._providers.get(name)
        if p is None:
            p = {
                "ollama": lambda: OllamaProvider(self.models.get("ollama")),
                "claude_cli": lambda: ClaudeCliProvider(self.models.get("claude_cli")),
                "anthropic": lambda: AnthropicProvider(),
                "mock": lambda: MockProvider(),
            }[name]()
            self._providers[name] = p
        return p

    # ------------------------------------------------------------ budget and usage
    @property
    def usd_total(self) -> float:
        return sum(u.usd_equivalent for u in self._usage.values())

    def _price(self, model: str, inp: int, cached: int, out: int) -> float:
        p = self.models.get("pricing", {}).get(model)
        if not p:
            return 0.0
        return (inp * p["input"] + cached * p.get("cache_read", 0.0) + out * p["output"]) / 1e6

    def _add_usage(self, provider: str, model: str, inp: int, cached: int, out: int, usd: float, ok: bool) -> None:
        u = self._usage.setdefault((provider, model), ModelUsage(model=model, provider=provider))
        u.calls += 1
        u.failures += 0 if ok else 1
        u.input_tokens += inp
        u.cached_input_tokens += cached
        u.output_tokens += out
        u.usd_equivalent += usd
        if provider == "claude_cli":
            self._cli_calls += 1

    def _check_warn(self) -> None:
        warn = float(self.models["budget"]["usd_warn_at"])
        if not self._warned and self.usd_total >= warn:
            self._warned = True
            msg = f"LLM spend has passed the warning level (${self.usd_total:.2f} of ${warn:.2f})."
            self._warnings.append(msg)
            log.warning(msg)

    def _check_caps(self, provider: str) -> None:
        cap = float(self.models["budget"]["usd_hard_cap_per_run"])
        if provider in ("claude_cli", "anthropic") and self.usd_total >= cap:
            raise HoldRun(
                f"LLM spend reached the hard cap (${self.usd_total:.2f} of ${cap:.2f}). Raise budget.usd_hard_cap_per_run "
                "in config/models.yaml or switch the LLM profile, then resume."
            )
        if provider == "claude_cli":
            limit = int(self.models.get("claude_cli", {}).get("max_calls_per_run", 0))
            if limit and self._cli_calls >= limit:
                raise HoldRun(
                    f"The claude CLI call limit for this run ({limit}) is reached. Raise claude_cli.max_calls_per_run "
                    "in config/models.yaml or switch the LLM profile, then resume."
                )

    def status(self) -> LLMStatus:
        used = {self.models["profiles"][self.profile][t] for t in set(self.models["tiers"].values())}
        fields: dict[str, Any] = {}
        for name, field in _STATUS_FIELD.items():
            if name not in used:
                fields[field] = "unused"
            else:
                state = getattr(self._providers.get(name), "state", "unknown")
                fields[field] = state if state in _OK_VALUES[field] else "unknown"
        return LLMStatus(
            profile=self.profile,  # type: ignore[arg-type]
            usage=[u.model_copy() for u in self._usage.values()], usd_equivalent_total=round(self.usd_total, 6),
            warn_at=float(self.models["budget"]["usd_warn_at"]), hard_cap=float(self.models["budget"]["usd_hard_cap_per_run"]),
            in_flight=self._in_flight, queued=self._queued, warnings=list(self._warnings), **fields,
        )

    # ------------------------------------------------------------ calls
    def _record(
        self, purpose: str, country: CountryId | None, month: int, provider: str, model: str, *, res: ProviderResult | None,
        usd: float, latency_ms: int, ok: bool, attempts: int, used_fallback: bool, error: str,
    ) -> None:
        inp, cached, out = (res.input_tokens, res.cached_input_tokens, res.output_tokens) if res else (0, 0, 0)
        self._add_usage(provider, model, inp, cached, out, usd, ok)
        self._check_warn()
        if self.on_call is not None:
            self.on_call(LLMCallRecord(
                ts_real=datetime.now(UTC).isoformat(timespec="milliseconds"), month=month, country=country, purpose=purpose,
                provider=provider, model=model, input_tokens=inp, cached_input_tokens=cached, output_tokens=out,
                latency_ms=latency_ms, usd_equivalent=usd, ok=ok, attempts=attempts, used_fallback=used_fallback, error=error[:500],
            ))

    async def _run(self, provider: Provider, sem: asyncio.Semaphore | None, req: ProviderRequest) -> ProviderResult:
        self._queued += 1
        try:
            if sem is not None:
                await sem.acquire()
        finally:
            self._queued -= 1
        self._in_flight += 1
        try:
            return await provider.call(req)
        finally:
            self._in_flight -= 1
            if sem is not None:
                sem.release()

    async def complete[T: BaseModel](
        self, purpose: Purpose, *, country: CountryId | None, month: int, system: str, prompt: str,
        schema: type[T], fallback: Callable[[], T], validate: Callable[[T], list[str]] | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> T:
        _tier, provider_name, model = self.route(purpose)
        if provider_name == "mock":
            out = fallback()
            self._record(purpose, country, month, "mock", model, res=None, usd=0.0, latency_ms=0, ok=True, attempts=1, used_fallback=True, error="")
            return out
        provider = self._provider(provider_name)
        json_schema = strict_schema(schema)
        sem = self._sems.get(provider_name)
        errors: list[str] = []
        last_error = ""
        for attempt in range(1, MAX_RETRIES + 2):
            self._check_caps(provider_name)
            text = prompt
            if errors:
                text += (
                    "\n\nYour previous reply was rejected:\n- " + "\n- ".join(errors[:6])
                    + "\nReply again with corrected JSON only, following the schema exactly."
                )
            req = ProviderRequest(purpose, model, system, text, json_schema, max_tokens)
            t0 = time.monotonic()
            try:
                res = await self._run(provider, sem, req)
            except ProviderError as e:
                last_error = str(e)
                errors = [last_error]
                latency = int((time.monotonic() - t0) * 1000)
                self._record(purpose, country, month, provider_name, model, res=None, usd=0.0, latency_ms=latency, ok=False,
                             attempts=attempt, used_fallback=attempt > MAX_RETRIES, error=last_error)
                continue
            latency = int((time.monotonic() - t0) * 1000)
            usd = res.cost_usd if res.cost_usd is not None else self._price(model, res.input_tokens, res.cached_input_tokens, res.output_tokens)
            try:
                out = parse_output(res.data, schema, json_schema)
                problems = validate(out) if validate else []
            except Exception as e:  # pydantic ValidationError, ValueError, JSON errors
                problems = [_short(e)]
                out = None
            if out is not None and not problems:
                self._record(purpose, country, month, provider_name, model, res=res, usd=usd, latency_ms=latency, ok=True,
                             attempts=attempt, used_fallback=False, error="")
                return out
            errors = problems
            last_error = "; ".join(problems)[:500]
            self._record(purpose, country, month, provider_name, model, res=res, usd=usd, latency_ms=latency, ok=False,
                         attempts=attempt, used_fallback=attempt > MAX_RETRIES, error=last_error)
        log.warning("%s: fallback after %d attempts (%s)", purpose, MAX_RETRIES + 1, last_error)
        return fallback()


_OK_VALUES: dict[str, tuple[str, ...]] = {
    "ollama": ("ok", "unreachable", "model_missing"),
    "claude_cli": ("ok", "missing", "not_signed_in", "limit_reached"),
    "anthropic_api": ("ok", "missing_key", "error"),
}


def _short(e: Exception) -> str:
    """One compact line for the model to read: field paths and messages, not pydantic's URLs."""
    if isinstance(e, ValidationError):
        parts = [f"{'.'.join(str(x) for x in d['loc']) or 'reply'}: {d['msg']}" for d in e.errors()[:5]]
        return "; ".join(parts)
    return str(e)[:300]
