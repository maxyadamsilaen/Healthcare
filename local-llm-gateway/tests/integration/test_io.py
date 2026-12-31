import json
import socket
from uuid import uuid4

import asyncpg
import httpx
import pytest

from gateway.infrastructure.audit import Repository
from gateway.infrastructure.settings import Settings
from tests.conftest import MIN, PATH


async def test_database(lab):
    pool = lab.s.pool
    async with pool.acquire() as db:
        assert await db.fetchval("select current_database()") == "gateway_test"
        assert await db.fetchval("select current_user") == "gateway_runtime"
        assert int(await db.fetchval("show server_version_num")) // 10000 == 17
        assert (
            await db.fetchval(
                "SELECT count(*) FROM pg_indexes WHERE schemaname='llm_gateway'"
            )
            == 6
        )
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await db.execute("DELETE FROM llm_gateway.llm_usage_logs WHERE false")
        with pytest.raises(asyncpg.ForeignKeyViolationError):
            await db.execute(
                "INSERT INTO llm_gateway.provider_attempts VALUES ($1,1,'a','m','initial',NULL,'success',NULL,0)",
                uuid4(),
            )
    rid = (await lab.a.post(PATH, json=MIN)).headers["x-request-id"]
    await lab.s.audit.flush()
    row = (await lab.a.get("/requests/" + rid)).json()
    row["request_id"] = uuid4()
    row["started"] = await pool.fetchval("select now()")
    row["attempts"] *= 2
    with pytest.raises(asyncpg.UniqueViolationError):
        await Repository(pool).save(row)
    assert not await pool.fetchval(
        "select 1 from llm_gateway.llm_usage_logs where request_id=$1",
        row["request_id"],
    )


async def test_retry_http(lab, caplog):
    for code, expected in [(429, 200), (503, 200), (401, 502), (400, 400)]:
        lab.m.actions.append(code)
        before = len(lab.m.calls)
        res = await lab.a.post(
            PATH, json=MIN | dict(messages=[dict(role="user", content="SENTINEL")])
        )
        assert res.status_code == expected
        assert len(lab.m.calls) - before == (2 if expected == 200 else 1)
        await lab.s.audit.flush()
        detail = await lab.a.get("/requests/" + res.headers["x-request-id"])
        assert "SENTINEL" not in caplog.text + res.text + detail.text
        assert len(detail.json()["attempts"]) == len(lab.m.calls) - before
    assert (await lab.a.post(PATH, json=MIN | dict(model="private"))).status_code == 404


async def test_transport(env):
    from gateway.infrastructure.sdk import Adapter

    attempts = []

    def handler(request):
        attempts.append(request)
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion"]})
        return httpx.Response(
            200,
            json=dict(
                id="x",
                model="x",
                object="chat.completion",
                created=1,
                choices=[
                    dict(
                        index=0,
                        finish_reason="stop",
                        message=dict(role="assistant", content="ok"),
                    )
                ],
            ),
        )

    for mode in ("cloud_free", "ollama"):
        cfg = Settings(mode=mode, allow_cloud=True, groq_free_confirmed=True)
        reg, _, keys = cfg.load()
        adapter = Adapter(cfg.urls(), keys, httpx.MockTransport(handler))
        try:
            ready = await adapter.probe(reg)
            assert ready == ({"small"} if mode == "ollama" else {"free", "groq"})
            for t in reg.targets:
                await adapter.complete(t, dict(messages=MIN["messages"]), 10)
                req = attempts[-1]
                assert str(req.url) == cfg.urls()[t.endpoint] + "/chat/completions"
                assert req.headers["authorization"] == "Bearer " + keys[t.credential]
                assert json.loads(req.content)["model"] == t.model
        finally:
            await adapter.close()
    assert len(attempts) == 6


def test_egress():
    from pytest_socket import SocketConnectBlockedError

    with socket.socket() as s, pytest.raises(SocketConnectBlockedError):
        s.connect(("192.0.2.1", 443))


async def test_compare(lab):
    from examples.client import compare

    lab.m.actions.append(400)
    rows = await compare(lab.a)
    assert "error" in rows[0] and rows[1]["model"] == "synthetic-large"
    rows = await compare(lab.a)
    assert [row["model"] for row in rows] == ["synthetic-small", "synthetic-large"]
    assert len(lab.m.calls) == 4 and all(
        call[1]["messages"] == MIN["messages"] for call in lab.m.calls
    )


def test_mapping():
    from types import SimpleNamespace

    from gateway.infrastructure.sdk import mapped

    for code, expected in [
        (408, "timeout"),
        (403, "provider_auth"),
        (504, "transient"),
        (404, "upstream"),
    ]:
        assert mapped(SimpleNamespace(status_code=code)).code == expected
    for value in ("invalid", "Sun, 06 Nov 1994 08:49:37 GMT"):
        assert (
            mapped(
                SimpleNamespace(
                    status_code=429,
                    response=SimpleNamespace(headers={"retry-after": value}),
                )
            ).delay
            == 0
        )


async def test_trace_sql(lab):
    from pathlib import Path

    rid = (await lab.a.post(PATH, json=MIN)).headers["x-request-id"]
    await lab.s.audit.flush()
    sql = Path("docs/trace.sql").read_text().split(";")
    result = await lab.s.pool.fetchrow(sql[0], "client-a", rid)
    assert result["requests"] == 1 and result["inputs"] == 10000
    assert len(await lab.s.pool.fetch(sql[1], "client-a", rid)) == 1
    assert not await lab.s.pool.fetch(sql[1], "client-b", rid)


async def test_probe_failure(lab):
    from types import SimpleNamespace

    from gateway.interface.api import ready

    lab.s.adapter.urls["fixture"] = "http://127.0.0.1:0/v1"
    assert not await ready(SimpleNamespace(state=lab.s))


async def test_destination_and_metrics(lab):
    assert (await lab.a.get("/metrics")).json()["audit_lost"] == 0
    with pytest.raises(httpx.ConnectError, match="destination blocked"):
        await lab.s.adapter.http.get("https://example.invalid/v1/models")
    assert not lab.m.calls
