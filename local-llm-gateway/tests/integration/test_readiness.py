import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from tests.conftest import MIN, PATH
from tests.unit.test_regression import ORDER, formatted


async def test_actual_schema(lab):
    res = await lab.a.post(PATH, json=formatted(ORDER))
    assert res.status_code == 200
    assert lab.m.calls[0][1]["response_format"]["json_schema"]["schema"] == ORDER
    assert res.json()["gateway_metadata"]["simulated"] is True
    assert (
        json.loads(res.json()["choices"][0]["message"]["content"])["lines"][0]["amount"]
        == 1
    )
    bad = await lab.a.post(
        PATH,
        json=formatted(
            {"type": "object", "properties": {"x": {"$ref": "https://example.invalid"}}}
        ),
    )
    assert bad.status_code == 400 and "example.invalid" not in bad.text


async def test_unready_and_recovery(lab):
    s = lab.s
    probe = s.adapter.probe
    url = lab.url[:-3] + "/health/readiness"
    s.adapter.probe = AsyncMock(return_value={"c"})
    assert (await lab.a.get(url)).status_code == 200
    assert [m["id"] for m in (await lab.a.get("/models")).json()["data"]] == [
        "chat-auto",
        "chat-smart",
    ]
    assert (await lab.a.post(PATH, json=MIN)).status_code == 503
    s.adapter.probe = AsyncMock(side_effect=TimeoutError())
    assert (await lab.a.get(url)).status_code == 503
    assert not s.engine.ready
    assert (await lab.a.post(PATH, json=MIN)).status_code == 503
    assert (await lab.a.post(PATH, json={})).status_code == 422
    assert (
        await lab.a.get("/models", headers={"authorization": "wrong"})
    ).status_code == 401
    s.adapter.probe = probe
    pool = s.pool
    s.pool = AsyncMock()
    s.pool.fetchval.side_effect = OSError()
    assert (await lab.a.get(url)).status_code == 503 and not s.engine.ready
    assert (await lab.a.post(PATH, json=MIN)).status_code == 503
    assert not lab.m.calls
    s.pool = pool
    s.expires = 0
    assert (await lab.a.post(PATH, json=MIN)).status_code == 200 and len(
        lab.m.calls
    ) == 1


async def test_coalescing(lab):
    from types import SimpleNamespace

    from gateway.interface.api import ready

    start, go = asyncio.Event(), asyncio.Event()

    async def probe(reg):
        start.set()
        await go.wait()
        return {"a"}

    s = lab.s
    s.adapter.probe = AsyncMock(side_effect=probe)
    app = SimpleNamespace(state=s)
    first = asyncio.create_task(ready(app))
    await start.wait()
    asyncio.get_running_loop().call_soon(go.set)
    assert await ready(app) and await first
    assert s.adapter.probe.await_count == 1


async def test_fast_only(env):
    import httpx

    from gateway.infrastructure.sdk import Adapter
    from gateway.infrastructure.settings import Settings

    cfg = Settings(mode="ollama", profile="fast")
    reg, _, sec = cfg.load()
    seen = []

    def reply(request):
        seen.append(json.loads(request.content)["model"])
        return (
            httpx.Response(200, json={"capabilities": ["completion"]})
            if len(seen) == 1
            else httpx.Response(200, content=b"broken")
        )

    adapter = Adapter(cfg.urls(), sec, httpx.MockTransport(reply))
    try:
        assert await adapter.probe(reg) == {"small"}
        assert not await adapter.probe(reg)
        assert seen == ["gemma3:4b"] * 2 and reg.deadline == 45000
    finally:
        await adapter.close()


async def test_disconnect_before_reply(lab):
    import httpx

    started, closed = asyncio.Event(), asyncio.Event()

    async def block(*args):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            closed.set()

    lab.s.adapter.complete = block
    task = asyncio.create_task(lab.a.post(PATH, json=MIN))
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises((asyncio.CancelledError, httpx.HTTPError)):
        await task
    await asyncio.wait_for(closed.wait(), 5)
    await lab.s.audit.flush()
    assert (await lab.a.get("/usage", params={"status": "cancelled"})).json()["totals"][
        "requests"
    ] >= 1


async def test_chunked_limit(lab):
    async def chunks():
        yield b" " * 200000
        yield b" " * 62145

    response = await lab.a.post(
        PATH, content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert (
        response.status_code == 422
        and response.json()["error"]["code"] == "body_limit"
        and not lab.m.calls
    )


async def test_failed_initial_probe_then_restore(lab, monkeypatch):
    # Simulate a new readiness cycle with no verified deployment.
    import os

    import httpx

    from gateway.infrastructure.sdk import Adapter
    from gateway.interface.api import create
    from tests.conftest import serve

    probe = Adapter.probe
    monkeypatch.setattr(Adapter, "probe", AsyncMock(side_effect=TimeoutError()))
    initial = create(dsn=os.environ["TEST_DSN"], urls={"fixture": lab.base})
    async with (
        serve(initial) as base,
        httpx.AsyncClient(
            base_url=base, headers=lab.a.headers, trust_env=False
        ) as client,
    ):
        assert not initial.state.engine.ready
        assert (await client.get("/models")).json()["data"] == []
        assert (
            await client.post(PATH, json=MIN)
        ).status_code == 503 and not lab.m.calls
        monkeypatch.setattr(Adapter, "probe", probe)
        assert (await client.get(base[:-3] + "/health/readiness")).status_code == 200
        assert (await client.post(PATH, json=MIN)).status_code == 200
        assert len(lab.m.calls) == 1
