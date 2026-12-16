import asyncio
import time

import httpx
import pytest

from polsim.agents.providers.base import ProviderRequest
from polsim.agents.providers.ollama import OllamaProvider, gpu_limit


async def _busy_share(limit: int, monkeypatch) -> tuple[float, int]:
    """Two callers against a fake Ollama: (share of the time it was busy, most calls at once)."""
    monkeypatch.setenv("POLSIM_GPU_LIMIT", str(limit))
    busy, now, most = 0.0, 0, 0

    async def answer(_: httpx.Request) -> httpx.Response:
        nonlocal busy, now, most
        now += 1
        most = max(most, now)
        t = time.monotonic()
        await asyncio.sleep(0.1)
        busy += time.monotonic() - t
        now -= 1
        return httpx.Response(200, json={"message": {"content": "{}"}})

    prov = OllamaProvider({}, client=httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    req = ProviderRequest("president", "m", "s", "p", {}, 10)
    t0 = time.monotonic()
    await asyncio.gather(*(prov.call(req) for _ in range(4)))
    return busy / (time.monotonic() - t0), most


async def test_limit_rests_between_calls(monkeypatch):
    share, most = await _busy_share(50, monkeypatch)
    assert most == 1 and share < 0.6


async def test_no_limit_keeps_parallel_calls(monkeypatch):
    _, most = await _busy_share(100, monkeypatch)
    assert most > 1


def test_limit_values(monkeypatch):
    monkeypatch.delenv("POLSIM_GPU_LIMIT", raising=False)
    assert gpu_limit({}) == 100 and gpu_limit({"gpu_limit_percent": 60}) == 60 and gpu_limit({"gpu_limit_percent": 1}) == 10
    monkeypatch.setenv("POLSIM_GPU_LIMIT", "lots")
    with pytest.raises(ValueError):
        gpu_limit({})
