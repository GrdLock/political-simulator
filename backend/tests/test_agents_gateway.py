import asyncio
import json

import httpx
import pytest
from pydantic import BaseModel, Field
from test_agents_support import FakeProvider, gateway, static_with

from polsim.agents.providers import (
    AnthropicProvider,
    ClaudeCliProvider,
    OllamaProvider,
    ProviderError,
    ProviderRequest,
)
from polsim.agents.providers.claude_cli import clean_env, parse_cli_output
from polsim.agents.providers.ollama import seed_for, temperature_for
from polsim.agents.schema import extract_json, parse_output, strict_schema
from polsim.contracts.events import LLMCallRecord
from polsim.contracts.interfaces import HoldRun


class Inner(BaseModel):
    name: str
    score: int = Field(ge=0, le=100)


class Out(BaseModel):
    items: list[Inner]
    ok: bool
    pct: float = 0.0
    note: str | None = None


GOOD = json.dumps({"items": [{"name": "a", "score": 5}], "ok": True, "pct": 1.5, "note": None})


def fb() -> Out:
    return Out(items=[], ok=False)


async def ask(gw, purpose="citizen_chatter", validate=None, schema=Out, fallback=fb):
    return await gw.complete(purpose, country="R", month=3, system="sys", prompt="p", schema=schema, fallback=fallback,
                             validate=validate)


# ---------------------------------------------------------------- routing
async def test_routing_per_profile_and_tier():
    ollama, cli = FakeProvider([GOOD], "ollama"), FakeProvider([GOOD], "claude_cli")
    gw = gateway("plan", providers={"ollama": ollama, "claude_cli": cli})
    await ask(gw, "citizen_chatter")  # local tier -> ollama
    await ask(gw, "citizen_vote")  # haiku -> claude_cli
    await ask(gw, "bill_compiler")  # sonnet -> claude_cli
    assert len(ollama.calls) == 1 and len(cli.calls) == 2
    assert ollama.calls[0].model == "qwen3.5:9b"
    assert [r.model for r in cli.calls] == ["claude-haiku-5-5", "claude-sonnet-5-5"]
    gw.set_profile("local")
    await ask(gw, "bill_compiler")
    assert len(ollama.calls) == 2 and ollama.calls[1].model == "qwen3.5:9b"  # every tier runs the local model


async def test_set_profile_rejects_unknown():
    with pytest.raises(ValueError):
        gateway("local").set_profile("nope")


async def test_mock_profile_returns_fallback_without_provider():
    recs: list[LLMCallRecord] = []
    gw = gateway("mock", records=recs)
    out = await ask(gw)
    assert out == fb()
    assert recs[0].provider == "mock" and recs[0].used_fallback


# ---------------------------------------------------------------- repair and fallback
async def test_invalid_json_is_repaired_with_error_text():
    recs: list[LLMCallRecord] = []
    p = FakeProvider(['{"items": "oops"}', GOOD])
    gw = gateway(providers={"ollama": p}, records=recs)
    out = await ask(gw)
    assert out.items[0].name == "a"
    assert len(p.calls) == 2
    assert "rejected" in p.calls[1].prompt and "items" in p.calls[1].prompt
    assert [r.ok for r in recs] == [False, True] and [r.attempts for r in recs] == [1, 2]


async def test_validate_errors_are_fed_back_then_accepted():
    p = FakeProvider([GOOD, json.dumps({"items": [{"name": "b", "score": 9}], "ok": True})])

    def validate(o: Out) -> list[str]:
        return [] if o.items[0].name == "b" else ["name must be b"]

    out = await ask(gateway(providers={"ollama": p}), validate=validate)
    assert out.items[0].name == "b"
    assert "name must be b" in p.calls[1].prompt


async def test_fallback_after_two_retries_and_every_attempt_recorded():
    recs: list[LLMCallRecord] = []
    p = FakeProvider(["not json at all"])
    out = await ask(gateway(providers={"ollama": p}, records=recs))
    assert out == fb()
    assert len(p.calls) == 3 and len(recs) == 3
    assert [r.used_fallback for r in recs] == [False, False, True]
    assert not any(r.ok for r in recs)


async def test_provider_errors_retry_then_fallback():
    recs: list[LLMCallRecord] = []
    p = FakeProvider([ProviderError("timeout")])
    out = await ask(gateway(providers={"ollama": p}, records=recs))
    assert out == fb() and len(recs) == 3 and recs[-1].used_fallback and recs[0].error == "timeout"


async def test_hold_run_propagates_from_provider():
    p = FakeProvider([HoldRun("Ollama down")])
    with pytest.raises(HoldRun, match="Ollama down"):
        await ask(gateway(providers={"ollama": p}))


# ---------------------------------------------------------------- budget
async def test_usd_cap_raises_hold_run_and_warns_first():
    static = static_with(usd_hard_cap_per_run=10.0, usd_warn_at=5.0)
    p = FakeProvider([GOOD], "anthropic", cost=6.0)
    gw = gateway("api", static=static, providers={"anthropic": p})
    await ask(gw, "bill_compiler")
    st = gw.status()
    assert st.usd_equivalent_total == 6.0 and any("warning level" in w for w in st.warnings)
    await ask(gw, "bill_compiler")
    with pytest.raises(HoldRun, match="hard cap"):
        await ask(gw, "bill_compiler")
    assert len(p.calls) == 2


async def test_local_profile_ignores_usd_cap():
    gw = gateway("local", static=static_with(usd_hard_cap_per_run=0.0), providers={"ollama": FakeProvider([GOOD])})
    await ask(gw)


async def test_claude_cli_call_limit():
    static = static_with(claude_cli={"max_calls_per_run": 2})
    p = FakeProvider([GOOD], "claude_cli")
    gw = gateway("plan", static=static, providers={"claude_cli": p})
    await ask(gw, "bill_compiler")
    await ask(gw, "bill_compiler")
    with pytest.raises(HoldRun, match="call limit"):
        await ask(gw, "bill_compiler")


async def test_seed_totals_from_stored_records():
    static = static_with(claude_cli={"max_calls_per_run": 2})
    recs = [
        LLMCallRecord(ts_real="x", month=1, country=None, purpose="bill_compiler", provider="claude_cli",
                      model="claude-sonnet-5-5", input_tokens=10, output_tokens=5, usd_equivalent=1.5)
        for _ in range(2)
    ]
    gw = gateway("plan", static=static, providers={"claude_cli": FakeProvider([GOOD], "claude_cli")})
    gw.seed_totals(recs)
    assert gw.status().usd_equivalent_total == 3.0 and gw.status().usage[0].calls == 2
    with pytest.raises(HoldRun):
        await ask(gw, "bill_compiler")


async def test_status_in_flight_queued_and_concurrency():
    p = FakeProvider([GOOD], delay=0.05)
    gw = gateway(providers={"ollama": p})  # ollama concurrency = 2
    tasks = [asyncio.create_task(ask(gw)) for _ in range(5)]
    await asyncio.sleep(0.02)
    st = gw.status()
    assert st.in_flight == 2 and st.queued == 3
    await asyncio.gather(*tasks)
    assert p.peak == 2 and gw.status().in_flight == 0 and gw.status().queued == 0
    assert gw.status().ollama == "ok" and gw.status().claude_cli == "unused"


# ---------------------------------------------------------------- schema
def test_strict_schema_closed_required_and_inlined():
    s = strict_schema(Out)
    text = json.dumps(s)
    assert "$ref" not in text and "$defs" not in text and "minimum" not in text
    assert s["additionalProperties"] is False and s["required"] == ["items", "ok", "pct", "note"]
    inner = s["properties"]["items"]["items"]
    assert inner["additionalProperties"] is False and inner["required"] == ["name", "score"]


def test_coercion_of_small_model_slips():
    s = strict_schema(Out)
    raw = '```json\n{"items": {"name": 7, "score": "21%"}, "ok": "true", "pct": "1,250.5"}\n```'
    o = parse_output(raw, Out, s)
    assert o.items[0].score == 21 and o.items[0].name == "7" and o.ok is True and o.pct == 1250.5
    assert extract_json('Sure! {"a": 1} hope that helps') == {"a": 1}
    assert parse_output({"items": [{"name": "x", "score": 4.0}], "ok": "no"}, Out, s).ok is False
    with pytest.raises(ValueError):
        extract_json("nothing here")


# ---------------------------------------------------------------- claude CLI
def cli_json(**kw):
    base = {"type": "result", "is_error": False, "result": "", "structured_output": {"ok": True}, "total_cost_usd": 0.0123,
            "usage": {"input_tokens": 7, "output_tokens": 9, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 3}}
    base.update(kw)
    return json.dumps(base)


def test_cli_parsing_structured_output_and_usage():
    r = parse_cli_output(cli_json())
    assert r.data == {"ok": True} and r.cost_usd == 0.0123
    assert (r.input_tokens, r.cached_input_tokens, r.output_tokens) == (10, 100, 9)
    r2 = parse_cli_output(cli_json(structured_output=None, result='```json\n{"ok": false}\n```'))
    assert "ok" in r2.data


def test_cli_parsing_not_signed_in_and_limit_are_hold_run():
    with pytest.raises(HoldRun, match="not signed in"):
        parse_cli_output(cli_json(is_error=True, result="Not logged in - Please run /login"))
    with pytest.raises(HoldRun, match="usage limit"):
        parse_cli_output(cli_json(is_error=True, result="Claude usage limit reached. Your limit will reset at 5pm"))
    with pytest.raises(HoldRun, match="usage limit"):
        parse_cli_output("", "5-hour limit reached", 1)
    with pytest.raises(ProviderError):
        parse_cli_output(cli_json(is_error=True, result="something odd"))


class FakeProc:
    def __init__(self, out: str, err: str = "", rc: int = 0, hang: bool = False):
        self.out, self.err, self.returncode, self.hang = out, err, rc, hang
        self.stdin_data = b""
        self.killed = False

    async def communicate(self, data: bytes):
        self.stdin_data = data
        if self.hang:
            await asyncio.sleep(10)
        return self.out.encode(), self.err.encode()

    def kill(self):
        self.killed = True

    async def wait(self):
        return 0


def spawner(proc: FakeProc, seen: dict):
    async def spawn(*argv, **kw):
        seen["argv"], seen["kw"] = list(argv), kw
        import os

        seen["cwd_listing"] = os.listdir(kw["cwd"])
        return proc

    return spawn


def req(system="SYS", prompt="PROMPT") -> ProviderRequest:
    return ProviderRequest("bill_compiler", "claude-sonnet-5-5", system, prompt, strict_schema(Out))


async def test_cli_provider_argv_env_cwd_and_stdin(monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "cli")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("KEEP_ME", "yes")
    seen: dict = {}
    proc = FakeProc(cli_json())
    p = ClaudeCliProvider({"effort": "low", "timeout_s": 5}, exe="claude", spawn=spawner(proc, seen))
    res = await p.call(req())
    a = seen["argv"]
    assert a[:2] == ["claude", "-p"] and a[a.index("--model") + 1] == "claude-sonnet-5-5"
    assert a[a.index("--tools") + 1] == "" and a[a.index("--system-prompt") + 1] == "SYS"
    assert a[a.index("--output-format") + 1] == "json" and "--strict-mcp-config" in a and "--no-session-persistence" in a
    assert a[a.index("--setting-sources") + 1] == "" and a[a.index("--effort") + 1] == "low"
    assert json.loads(a[a.index("--json-schema") + 1])["additionalProperties"] is False
    assert proc.stdin_data == b"PROMPT" and res.data == {"ok": True} and p.state == "ok"
    env = seen["kw"]["env"]
    assert "CLAUDECODE" not in env and "CLAUDE_CODE_ENTRYPOINT" not in env and "ANTHROPIC_API_KEY" not in env
    assert env["KEEP_ME"] == "yes" and seen["cwd_listing"] == []


async def test_cli_provider_long_system_prompt_goes_to_stdin():
    seen: dict = {}
    proc = FakeProc(cli_json())
    p = ClaudeCliProvider(exe="claude", spawn=spawner(proc, seen))
    await p.call(req(system="x" * 20000))
    assert len(" ".join(seen["argv"])) < 20000 and b"x" * 20000 in proc.stdin_data


async def test_cli_provider_timeout_missing_exe_and_signin(monkeypatch):
    p = ClaudeCliProvider({"timeout_s": 0.05}, exe="claude", spawn=spawner(FakeProc("", hang=True), {}))
    with pytest.raises(ProviderError, match="timed out"):
        await p.call(req())
    monkeypatch.setattr("shutil.which", lambda _: None)
    with pytest.raises(HoldRun, match="not found"):
        await ClaudeCliProvider().call(req())
    p3 = ClaudeCliProvider(exe="claude", spawn=spawner(FakeProc(cli_json(is_error=True, result="Not logged in"), rc=1), {}))
    with pytest.raises(HoldRun):
        await p3.call(req())
    assert p3.state == "not_signed_in"


def test_clean_env_filters():
    e = clean_env({"CLAUDECODE": "1", "CLAUDE_CODE_X": "1", "PATH": "p", "ANTHROPIC_API_KEY": "k"})
    assert e == {"PATH": "p"}


# ---------------------------------------------------------------- ollama
def ollama(handler, **kw):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OllamaProvider({"num_ctx": 4096, "keep_alive": "5m", "think": False}, client=client, **kw)


async def test_ollama_payload_and_result():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"message": {"content": GOOD}, "prompt_eval_count": 50, "eval_count": 12, "done_reason": "stop"})

    p = ollama(handler)
    r = await p.call(ProviderRequest("citizen_chatter", "m", "S", "U", strict_schema(Out), 321))
    b = seen["body"]
    assert seen["url"].endswith("/api/chat") and b["think"] is False and b["stream"] is False
    assert b["format"]["additionalProperties"] is False and b["keep_alive"] == "5m"
    assert b["options"]["num_ctx"] == 4096 and b["options"]["num_predict"] == 321 and b["options"]["temperature"] == 0.7
    assert b["options"]["seed"] == seed_for("S", "U") == seed_for("S", "U") != seed_for("S", "U2")
    assert [m["role"] for m in b["messages"]] == ["system", "user"]
    assert (r.input_tokens, r.output_tokens, r.cost_usd) == (50, 12, 0.0) and p.state == "ok"
    assert temperature_for("bill_compiler") == temperature_for("citizen_vote") == 0.2


async def test_ollama_unreachable_retries_then_hold_run():
    n = {"c": 0}

    def handler(request):
        n["c"] += 1
        raise httpx.ConnectError("refused")

    p = ollama(handler, unreachable_retry_s=0.04, retry_every_s=0.01)
    with pytest.raises(HoldRun, match="ollama serve"):
        await p.call(req())
    assert n["c"] >= 3 and p.state == "unreachable"


async def test_ollama_recovers_during_retry_window():
    n = {"c": 0}

    def handler(request):
        n["c"] += 1
        if n["c"] < 3:
            raise httpx.ConnectError("refused")
        return httpx.Response(200, json={"message": {"content": GOOD}})

    assert (await ollama(handler, unreachable_retry_s=1, retry_every_s=0.01).call(req())).data == GOOD


async def test_ollama_model_missing_and_truncation():
    p = ollama(lambda r: httpx.Response(404, json={"error": "model 'x' not found"}))
    with pytest.raises(HoldRun, match="ollama pull"):
        await p.call(req())
    assert p.state == "model_missing"
    p2 = ollama(lambda r: httpx.Response(200, json={"message": {"content": "{"}, "done_reason": "length"}))
    with pytest.raises(ProviderError, match="cap"):
        await p2.call(req())


# ---------------------------------------------------------------- anthropic
class Block:
    type = "text"

    def __init__(self, text):
        self.text = text


class Usage:
    input_tokens, output_tokens, cache_read_input_tokens, cache_creation_input_tokens = 11, 22, 33, 0


class Msg:
    def __init__(self, text=GOOD, stop="end_turn"):
        self.content, self.stop_reason, self.usage = [Block(text)], stop, Usage()


class FakeClient:
    def __init__(self, msg):
        self.kw = {}
        outer = self

        class M:
            async def create(self, **kw):
                outer.kw = kw
                return msg

        self.messages = M()


async def test_anthropic_request_shape_and_usage():
    c = FakeClient(Msg())
    r = await AnthropicProvider(client=c).call(req())
    kw = c.kw
    assert kw["output_config"]["format"]["type"] == "json_schema" and kw["output_config"]["effort"] == "low"
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral"} and kw["system"][0]["text"] == "SYS"
    assert "temperature" not in kw and "thinking" not in kw and kw["model"] == "claude-sonnet-5-5"
    assert (r.input_tokens, r.cached_input_tokens, r.output_tokens) == (11, 33, 22) and isinstance(r.data, dict)


async def test_anthropic_refusal_truncation_and_missing_key(monkeypatch):
    with pytest.raises(ProviderError, match="refused"):
        await AnthropicProvider(client=FakeClient(Msg("", "refusal"))).call(req())
    with pytest.raises(ProviderError, match="token cap"):
        await AnthropicProvider(client=FakeClient(Msg("{", "max_tokens"))).call(req())
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    p = AnthropicProvider()
    with pytest.raises(HoldRun, match="ANTHROPIC_API_KEY"):
        await p.call(req())
    assert p.state == "missing_key"
