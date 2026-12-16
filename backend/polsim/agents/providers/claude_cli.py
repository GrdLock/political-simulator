"""Drives the user's signed-in `claude` binary in print mode, so calls spend plan usage (no API key involved)."""

import asyncio
import json
import os
import shutil
import tempfile
from typing import Any

from ...contracts.interfaces import HoldRun
from ..schema import extract_json
from .base import ProviderError, ProviderRequest, ProviderResult

MAX_ARG_CHARS = 12_000
"""Windows allows ~32k characters per command line. Longer system prompts go to stdin instead of an argument."""

_NOT_SIGNED_IN = ("not logged in", "please run /login", "invalid api key", "authentication_error", "oauth token has expired")
_LIMIT = ("usage limit", "limit reached", "rate limit", "out of extra usage", "you've hit your", "resets at", "quota")


def clean_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """No nested-session markers (CLAUDECODE, CLAUDE_CODE_*), and no API key, so the call uses the plan login."""
    src = os.environ if env is None else env
    return {
        k: v for k, v in src.items()
        if k != "CLAUDECODE" and not k.startswith("CLAUDE_CODE_") and k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
    }


def parse_cli_output(stdout: str, stderr: str = "", returncode: int = 0) -> ProviderResult:
    """Turn `claude -p --output-format json` output into a ProviderResult, or raise HoldRun / ProviderError."""
    text = stdout.strip()
    obj: Any = None
    if text:
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            try:
                obj = extract_json(text)
            except (ValueError, json.JSONDecodeError):
                obj = None
    if isinstance(obj, list):  # verbose/stream style: the last `result` entry is the answer
        obj = next((x for x in reversed(obj) if isinstance(x, dict) and x.get("type") == "result"), None)
    if not isinstance(obj, dict):
        _check_text(f"{stdout}\n{stderr}")
        raise ProviderError(f"claude exited {returncode} without a JSON result: {(stderr or stdout)[:200]}")
    result_text = str(obj.get("result") or "")
    if obj.get("is_error") or returncode != 0:
        _check_text(f"{result_text}\n{stderr}")
        raise ProviderError(f"claude reported an error: {(result_text or stderr)[:200]}")
    u = obj.get("usage") or {}
    cached = int(u.get("cache_read_input_tokens") or 0)
    created = int(u.get("cache_creation_input_tokens") or 0)
    data = obj.get("structured_output")
    if data is None:
        data = result_text
    cost = obj.get("total_cost_usd")
    return ProviderResult(
        data=data, input_tokens=int(u.get("input_tokens") or 0) + created, cached_input_tokens=cached,
        output_tokens=int(u.get("output_tokens") or 0), cost_usd=float(cost) if cost is not None else None,
    )


def _check_text(text: str) -> None:
    low = text.lower()
    if any(m in low for m in _NOT_SIGNED_IN):
        raise HoldRun("The claude CLI is not signed in. Run `claude` once in a terminal and sign in, then resume.")
    if any(m in low for m in _LIMIT):
        raise HoldRun(
            "Your Claude plan usage limit is reached. Wait for the limit to reset (or switch the LLM profile), then resume."
        )


class ClaudeCliProvider:
    name = "claude_cli"

    def __init__(self, cfg: dict[str, Any] | None = None, *, exe: str | None = None, spawn: Any = None):
        cfg = cfg or {}
        self.effort = str(cfg.get("effort", "low"))
        self.timeout = float(cfg.get("timeout_s", 120))
        self._exe = exe
        self._spawn = spawn or asyncio.create_subprocess_exec
        self.state = "unknown"

    def exe(self) -> str:
        path = self._exe or shutil.which("claude")
        if not path:
            self.state = "missing"
            raise HoldRun("The `claude` CLI was not found on PATH. Install Claude Code and sign in, or switch the LLM profile.")
        return path

    def argv(self, req: ProviderRequest, system_arg: str) -> list[str]:
        return [
            self.exe(), "-p", "--model", req.model, "--effort", self.effort, "--tools", "", "--strict-mcp-config",
            "--setting-sources", "", "--no-session-persistence", "--system-prompt", system_arg,
            "--output-format", "json", "--json-schema", json.dumps(req.schema, separators=(",", ":")),
        ]

    async def call(self, req: ProviderRequest) -> ProviderResult:
        schema_len = len(json.dumps(req.schema))
        if schema_len > 15_000:
            raise ProviderError("schema too large for a command line")
        if len(req.system) > MAX_ARG_CHARS:
            system_arg, stdin = "Follow the instructions at the start of the user message.", f"{req.system}\n\n{req.prompt}"
        else:
            system_arg, stdin = req.system, req.prompt
        argv = self.argv(req, system_arg)
        with tempfile.TemporaryDirectory(prefix="polsim-claude-") as cwd:
            try:
                proc = await self._spawn(
                    *argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE, cwd=cwd, env=clean_env(),
                )
            except FileNotFoundError as e:
                self.state = "missing"
                raise HoldRun("The `claude` CLI could not be started. Check that Claude Code is installed.") from e
            try:
                out, err = await asyncio.wait_for(proc.communicate(stdin.encode("utf-8")), self.timeout)
            except TimeoutError as e:
                proc.kill()
                await proc.wait()
                raise ProviderError(f"claude timed out after {self.timeout:.0f}s") from e
        try:
            res = parse_cli_output(out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), proc.returncode or 0)
        except HoldRun as e:
            self.state = "not_signed_in" if "signed in" in str(e) else "limit_reached"
            raise
        self.state = "ok"
        return res
