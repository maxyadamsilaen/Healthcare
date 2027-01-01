import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest

from tests.conftest import MIN, PATH


def body(trace, **options):
    return MIN | dict(
        model="chat-auto", gateway_options=dict(client_trace_id=trace, **options)
    )


async def test_clients(lab):
    trace = str(uuid4())
    a, b = await asyncio.gather(
        lab.sdk.chat.completions.create(
            messages=MIN["messages"],
            model="chat-auto",
            extra_body={"gateway_options": {"client_trace_id": trace}},
        ),
        lab.b.post(
            PATH, json=body(trace) | dict(response_format={"type": "json_object"})
        ),
    )
    assert b.json()["choices"][0]["message"]["content"] == '{"value": "demo"}'
    rid = a.gateway_metadata["request_id"]
    assert rid != b.headers["x-request-id"]
    await lab.s.audit.flush()
    for who, client in [("client-a", lab.a), ("client-b", lab.b)]:
        result = (await client.get("/usage", params={"trace": trace})).json()
        assert (
            result["totals"]["requests"] == 1 and result["data"][0]["principal"] == who
        )
    assert [m["id"] for m in (await lab.b.get("/models")).json()["data"]] == [
        "chat-auto",
        "chat-fast",
    ]
    for data in [
        MIN | dict(model="chat-smart"),
        body(trace, fallback_strategy="specified", fallback_models=["chat-smart"]),
    ]:
        assert (await lab.b.post(PATH, json=data)).status_code == 403
    assert (await lab.b.get("/requests/" + rid)).status_code == 404
    assert len(lab.m.calls) == 2


class Probe:
    def __init__(self, pool):
        self.pool = pool
        self.active = self.waiting = self.peak = 0
        self.full, self.free = asyncio.Event(), asyncio.Event()

    @asynccontextmanager
    async def acquire(self):
        self.waiting += 1
        if self.active == 5 and self.waiting == 2:
            self.full.set()
        async with self.pool.acquire() as db:
            self.waiting -= 1
            self.active += 1
            self.peak = max(self.peak, self.active)
            if self.active == 5 and self.waiting == 2:
                self.full.set()
            await self.free.wait()
            try:
                yield db
            finally:
                self.active -= 1


async def parallel(lab, n, trace):
    lab.m.barrier = asyncio.Barrier(n + 1)
    tasks = [
        asyncio.create_task(
            lab.a.post(PATH, json=body(trace, client_request_id=str(i)))
        )
        for i in range(n)
    ]
    await lab.m.barrier.wait()
    assert len(lab.m.calls) == n
    lab.m.barrier = None
    responses = await asyncio.gather(*tasks)
    assert [r.status_code for r in responses] == [200] * n
    assert len({r.headers["x-request-id"] for r in responses}) == n
    return responses


@pytest.mark.parametrize("repeat", range(3))
async def test_concurrency(repeat, lab):
    trace = str(uuid4())
    probe = Probe(lab.s.pool)
    lab.s.repo.pool = probe
    lab.s.audit.timeout = 20
    try:
        await parallel(lab, 7, trace)
        await asyncio.wait_for(probe.full.wait(), 10)
        assert probe.active == 5 and probe.waiting == 2
    finally:
        probe.free.set()
    await lab.s.audit.flush()
    lab.s.repo.pool = lab.s.pool
    rows = (await lab.a.get("/usage", params={"trace": trace})).json()["data"]
    assert (
        len({r["request_id"] for r in rows}) == 7
        and probe.peak == 5
        and not lab.s.audit.lost
    )
    print("simulated=true active provider=7 checkout=5 waiting=2 rows=7", trace)


async def test_trace(lab):
    trace = str(uuid4())
    results = await parallel(lab, 3, trace)
    await lab.s.audit.flush()
    usage = (
        await lab.a.get(
            "/usage",
            params=dict(
                trace=trace, status="success", alias="chat-auto", limit=1, offset=1
            ),
        )
    ).json()
    totals = usage["totals"]
    assert (
        len(usage["data"]) == 1
        and totals["requests"] == 3
        and totals["simulated_usd"] is None
        and totals["inputs"] == 30000
        and totals["outputs"] == 6000
    )
    for i, r in enumerate(results):
        row = (await lab.a.get("/requests/" + r.headers["x-request-id"])).json()
        assert row["client_request_id"] == str(i) and len(row["attempts"]) == 1
    again = await lab.a.post(PATH, json=body(trace, client_request_id="0"))
    assert again.headers["x-request-id"] not in [
        r.headers["x-request-id"] for r in results
    ]


async def test_no_failover(lab):
    lab.m.actions.extend([429, "ok"])
    res = await lab.a.post(PATH, json=body(str(uuid4())))
    assert res.status_code == 429 and res.headers["retry-after"] == "3"
    assert len(lab.m.calls) == 1
    await lab.s.audit.flush()
    info = (await lab.a.get("/requests/" + res.headers["x-request-id"])).json()
    assert info["provider"] == "gemini" and info["attempts"][0]["error"] == "throttled"


async def test_restart(lab):
    trace = str(uuid4())
    res = await lab.a.post(PATH, json=body(trace))
    await lab.s.audit.flush()
    _, url = await lab.launch()
    async with httpx.AsyncClient(
        base_url=url, headers=lab.a.headers, trust_env=False
    ) as client:
        record = (await client.get("/requests/" + res.headers["x-request-id"])).json()
        assert (
            record["trace"] == trace
            and record["provider"] == "gemini"
            and record["simulated"] is True
        )
        assert (await client.get("/models")).status_code == 200 and len(
            lab.m.calls
        ) == 1
