import asyncio
import json
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import asyncpg
import httpx
import pytest
from pydantic import SecretStr

from clinical.api import PATH
from clinical.models import ClinicalNoteIn
from clinical.protocol import Correlation, Failure
from clinical.repository import Identity, Snapshot
from scripts.results import inspect_rows
from tests.integration.test_agent import Decisions, Router, rows
from tests.support import NOTE, RESULTS, Stub, envelope, harness, post, result


def key():
    return {"Idempotency-Key": str(uuid4())}


async def test_restart_gateway_down():
    stub = Decisions(["{", RESULTS[1]])
    headers = key()
    async with harness(stub, router=Router) as (c, _):
        r = await c.post(PATH, json=NOTE, headers=headers)
        assert r.status_code == 200 and len(stub.posts) == 4
        assert r.headers["x-save-status"] == "saved"
        assert len(await rows(r)) == 1
    stub.ready = False
    for _ in range(2):
        async with harness(stub, router=Router) as (c, _):
            for _ in range(2):
                replay = await c.post(PATH, json=NOTE, headers=headers)
                assert replay.status_code == 200 and replay.json() == r.json()
                assert replay.headers["x-save-status"] == "already_saved"
                for name in ("x-result-id", "x-operation-id", "x-gateway-request-id"):
                    assert replay.headers[name] == r.headers[name]
                assert r.headers["x-request-id"] != replay.headers["x-request-id"]
                assert replay.headers["x-saved-attempts"] == "2"
                assert all(
                    replay.headers[k] == "0"
                    for k in (
                        "x-save-calls",
                        "x-extraction-attempts",
                        "x-agent-model-calls",
                    )
                )
            conflict = await c.post(
                PATH, json=NOTE | dict(text="other"), headers=headers
            )
            assert conflict.status_code == 409 and "x-result-id" not in conflict.headers
            assert len(stub.calls) == 7


async def test_parallel():
    stub = Stub()
    entered, release = asyncio.Event(), asyncio.Event()

    async def hold(req):
        entered.set()
        await release.wait()
        return httpx.Response(200, json=envelope())

    stub.response = hold
    async with harness(stub) as (c, app):
        headers = key()

        async def send():
            return await c.post(PATH, json=NOTE, headers=headers)

        first = asyncio.create_task(send())
        await entered.wait()
        second = asyncio.create_task(send())
        await asyncio.sleep(0.05)
        queued = await post(c)
        assert queued.status_code == 429 and queued.headers["retry-after"] == "2"
        release.set()
        a, b = await asyncio.gather(first, second)
        assert a.status_code == b.status_code == 200
        assert a.headers["x-result-id"] == b.headers["x-result-id"]
        assert len(await rows(a)) == 1 and len(stub.posts) == 1
        assert app.state.extractor.capacity == 2


def snapshot(repo):
    owner = Identity.bind(repo.cfg, ClinicalNoteIn(**NOTE), uuid4())
    return Snapshot(
        owner,
        "de",
        json.dumps(RESULTS[0]),
        1,
        uuid4(),
        uuid4(),
        "gemini-3.5-flash-lite",
        datetime.now(UTC),
        uuid4(),
        "gemini",
    )


async def test_db_race_and_privileges():
    async with harness(Stub()) as (_, app):
        repo = app.state.extractor.repo
        s = snapshot(repo)
        ids = Correlation.fresh()
        ids.execution = s.execution
        await repo.claim(s.owner, ids)
        await repo.reserve(s.owner, ids)
        barrier = asyncio.Barrier(2)

        async def insert():
            await barrier.wait()
            return await repo.save(s, time.monotonic() + 10, time.monotonic)

        a, b = await asyncio.gather(insert(), insert())
        assert a.result_id == b.result_id and {a.status, b.status} == {
            "saved",
            "already_saved",
        }
        assert (
            len(
                await inspect_rows(
                    "test", [s.owner.operation], caller="CALLER_SENTINEL"
                )
            )
            == 1
        )
        assert await repo.find(replace(s.owner, principal="other")) is None
        with pytest.raises(Failure) as err:
            await repo.save(
                replace(s, document=json.dumps(result())),
                time.monotonic() + 5,
                time.monotonic,
            )
        assert (
            err.value.status == 409
            and (await repo.find(s.owner)).result() == a.result()
        )
        async with repo.connection() as db:
            assert (
                await db.fetchval("SELECT current_database()")
                == "healthcare_results_test"
            )
            assert await db.fetchval("SELECT current_user") == "results_runtime_test"
            assert (
                await db.fetchval(
                    "SELECT jsonb_typeof(result) FROM clinical.extraction_results WHERE result_id=$1",
                    a.result_id,
                )
                == "object"
            )
            assert not await db.fetchval(
                "SELECT has_schema_privilege('clinical','CREATE')"
            )
            assert not await db.fetchval(
                "SELECT EXISTS (SELECT FROM pg_database WHERE datname='healthcare_results' AND has_database_privilege(oid,'CONNECT'))"
            )
            assert not await db.fetchval(
                "SELECT EXISTS (SELECT FROM pg_namespace WHERE nspname='llm_gateway')"
            )
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await db.execute("DELETE FROM clinical.extraction_results WHERE false")
        for updates in (
            dict(attempts=0),
            dict(attempts=11),
            dict(model="gemma3:4b"),
            dict(document="{}"),
        ):
            from clinical.repository import WRITE

            bad = replace(snapshot(repo), **updates)
            async with repo.connection() as db, db.transaction():
                with pytest.raises(asyncpg.CheckViolationError):
                    await db.fetchrow(
                        WRITE,
                        uuid4(),
                        bad.owner.principal,
                        bad.owner.operation,
                        bad.owner.fingerprint,
                        bad.language,
                        bad.document,
                        bad.attempts,
                        bad.trace,
                        bad.gateway,
                        bad.model,
                        "gemini",
                        True,
                        bad.validated,
                    )


@pytest.mark.parametrize(
    "case,calls,code",
    [
        ("ambiguous", 1, 200),
        ("temporary", 2, 200),
        ("permanent", 1, 503),
        ("twice", 2, 503),
    ],
)
async def test_db_faults(case, calls, code, monkeypatch, caplog):
    stub = Decisions([RESULTS[-1]])
    async with harness(stub, router=Router) as (c, app):
        repo = app.state.extractor.repo
        real = repo._insert
        count = []

        async def insert(s, ident):
            count.append(ident)
            if case == "ambiguous":
                await real(s, ident)
                raise ConnectionError()
            if case == "permanent":
                raise ValueError("DSN_SENTINEL")
            if case == "twice" or len(count) == 1:
                raise asyncpg.SerializationError()
            return await real(s, ident)

        monkeypatch.setattr(repo, "_insert", insert)
        r = await post(c)
        assert r.status_code == code and len(count) == calls and len(set(count)) == 1
        assert (
            r.headers["x-save-calls"] == "1"
            and len(stub.routes) == 1
            and len(stub.extracts) == 1
        )
        assert (
            len(await rows(r)) == int(code == 200)
            and "SENTINEL" not in caplog.text + r.text
        )
        if code != 200:
            assert (
                "x-save-status" not in r.headers
                and r.json()["error"]["code"] == "result_store_unavailable"
            )


async def test_rollback_and_cancel(monkeypatch):
    stub = Stub()
    async with harness(stub) as (c, app):
        repo = app.state.extractor.repo
        ready = asyncio.Event()
        real = asyncpg.Connection.fetchrow

        async def pause(self, sql, *args, **kwargs):
            row = await real(self, sql, *args, **kwargs)
            if sql.startswith("INSERT"):
                ready.set()
                await asyncio.Event().wait()
            return row

        monkeypatch.setattr(asyncpg.Connection, "fetchrow", pause)
        headers = key()
        task = asyncio.create_task(c.post(PATH, json=NOTE, headers=headers))
        await ready.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not await inspect_rows(
            "test", [UUID(headers["Idempotency-Key"])], caller="CALLER_SENTINEL"
        )
        assert len(stub.posts) == 1 and app.state.extractor.capacity == 2
        assert repo.pool.get_idle_size() == repo.pool.get_size()


async def test_db_recovery_before_model():
    stub = Stub()
    async with harness(stub) as (c, app):
        repo = app.state.extractor.repo
        original = repo.pool._connect_args, repo.pool._connect_kwargs.copy()
        repo.pool.set_connect_args(**(original[1] | {"port": 1}))
        assert (await c.get("/health")).status_code == 200
        assert (await c.get("/health/readiness")).status_code == 503
        assert (await post(c)).status_code == 503 and not stub.calls
        repo.pool.set_connect_args(*original[0], **original[1])
        assert (await c.get("/health/readiness")).status_code == 200
        repo.name = "healthcare_results"
        assert (await post(c)).status_code == 503 and not stub.posts
        repo.name = "healthcare_results_test"
        assert (await post(c)).status_code == 200
        repo.cfg.results_fingerprint_key = SecretStr("")
        assert (await post(c)).status_code == 503


async def test_bad_inputs_and_isolation():
    stub = Stub()
    async with harness(stub) as (c, _):
        for keyvalue in ("bad", str(UUID(int=0))):
            r = await c.post(PATH, json=NOTE, headers={"Idempotency-Key": keyvalue})
            assert r.status_code == 400 and not await rows(r)
        for name in (
            "action",
            "valid",
            "result",
            "attempts",
            "destination",
            "sql",
            "principal_id",
        ):
            assert (await post(c, NOTE | {name: True})).status_code == 422
        assert (
            await c.post("/v1/tools/save_result", json=NOTE)
        ).status_code == 404 and not stub.calls
    for file in Path("src/clinical").glob("*.py"):
        data = file.read_text()
        if file.name != "repository.py":
            assert "asyncpg" not in data and "clinical.extraction_results" not in data
        assert not any(
            term in data
            for term in (
                "11434",
                "import boto3",
                "import ollama",
                "from gateway",
                "import litellm",
            )
        )


def test_quality():
    from scripts.quality import evaluate

    assert evaluate(RESULTS)["status"] == "PASS"
    assert evaluate([result() for _ in range(5)])["status"] == "FAIL"


def test_client_no_false_success(capsys):
    from scripts.client import process

    posts = []

    def respond(req):
        posts.append(req)
        match len(posts):
            case 1:
                raise httpx.ConnectError("SECRET_SENTINEL")
            case 2:
                return httpx.Response(200, json=result())
            case 3:
                return httpx.Response(502)
            case _:
                return httpx.Response(
                    200,
                    json=RESULTS[-1],
                    headers={
                        "x-request-id": str(uuid4()),
                        "x-result-id": str(uuid4()),
                        "x-operation-id": req.headers["idempotency-key"],
                        "x-simulated": "true",
                        "x-provider": "gemini",
                        "x-provider-model": "gemini-3.5-flash-lite",
                        "x-trace-id": str(uuid4()),
                        "x-gateway-request-id": str(uuid4()),
                        "x-extraction-attempts": "1",
                        "x-agent-model-calls": "0",
                        "x-save-status": "saved",
                        "x-saved-attempts": "1",
                        "x-operation-attempts-used": "1",
                    },
                )

    with httpx.Client(
        transport=httpx.MockTransport(respond), base_url="http://127.0.0.1"
    ) as client:
        records = process(client, enumerate([NOTE] * 4, 1))
        assert [r["status"] for r in records] == [
            "unknown",
            "unverified",
            "failed",
            "saved",
        ]
        assert len({r["operation"] for r in records}) == len(posts) == 4
        assert records[-1]["result"] == RESULTS[-1]
    out = capsys.readouterr().out
    assert not any(v in out for v in ["SENTINEL", NOTE["id"], NOTE["text"], "Metf"])


async def test_different_principals_and_display_id(caplog):
    headers = key()
    stub = Stub()
    other = Stub()
    note = NOTE | dict(id="ID_SENTINEL", text="NOTE_SENTINEL")
    stub.response = httpx.Response(200, json=envelope(result(["OUTPUT_SENTINEL"])))
    async with harness(stub) as (c, _):
        first = await c.post(PATH, json=note, headers=headers)
        second = await post(c, note)
        assert first.status_code == second.status_code == 200
        assert first.headers["x-result-id"] != second.headers["x-result-id"]
    async with harness(other, ai_backend_api_key="OTHER_SENTINEL") as (c, _):
        c.headers["authorization"] = "Bearer OTHER_SENTINEL"
        third = await c.post(PATH, json=note, headers=headers)
        assert third.status_code == 200 and len(other.posts) == 1
        assert (
            third.headers["x-result-id"] != first.headers["x-result-id"]
            and third.json() != first.json()
        )
    assert "SENTINEL" not in caplog.text + str(first.headers)
    assert len(await rows(first)) == 1
    own = await inspect_rows(
        "test", [UUID(headers["Idempotency-Key"])], caller="OTHER_SENTINEL"
    )
    assert len(own) == 1 and str(own[0]["result_id"]) == third.headers["x-result-id"]


async def test_lost_reply_after_commit(monkeypatch):
    stub = Stub()
    headers = key()
    async with harness(stub) as (c, app):
        repo = app.state.extractor.repo
        real = repo.save
        committed = asyncio.Event()

        async def lost(*args):
            await real(*args)
            committed.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(repo, "save", lost)
        task = asyncio.create_task(c.post(PATH, json=NOTE, headers=headers))
        await committed.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        stub.ready = False
        r = await c.post(PATH, json=NOTE, headers=headers)
        assert r.status_code == 200 and r.headers["x-save-status"] == "already_saved"
        assert len(stub.posts) == len(await rows(r)) == 1


async def test_upgrade_populated_schema():
    """Replay 001 data after applying 002 inside a private rollback-only schema."""
    from clinical.repository import READ, WRITE, checked
    from scripts.results import connect, secrets_file

    schema = "upgrade_" + uuid4().hex
    db = await connect(
        "healthcare_results_test", "results_owner_test", secrets_file()["OWNER_TEST"]
    )
    tx = db.transaction()
    try:
        await tx.start()
        first, second = sorted(Path("migrations").glob("00[12]_*.sql"))
        await db.execute(first.read_text().replace("clinical", schema))
        owner = Identity("test", uuid4(), bytes(32))
        rid = uuid4()
        gateway = uuid4()
        await db.fetchrow(
            WRITE.replace("clinical.", schema + ".").split(" RETURNING")[0]
            + " RETURNING result_id",
            rid,
            owner.principal,
            owner.operation,
            owner.fingerprint,
            "de",
            json.dumps(RESULTS[0]),
            3,
            uuid4(),
            gateway,
            "synthetic-small",
            "offline",
            True,
            datetime.now(UTC),
        )
        await db.execute(second.read_text().replace("clinical.", schema + "."))
        assert tuple(
            await db.fetchrow(
                f"SELECT state,used,execution,lease_until FROM {schema}.extraction_operations WHERE principal_id=$1 AND operation_id=$2",
                owner.principal,
                owner.operation,
            )
        ) == ("SAVED", 3, None, None)
        third = (
            Path("migrations/003_cloud_origin.sql")
            .read_text()
            .replace("clinical.", schema + ".")
        )
        async with db.transaction():
            await db.execute(third)
        stored = checked(
            await db.fetchrow(
                READ.replace("clinical.", schema + "."),
                owner.principal,
                owner.operation,
            ),
            owner,
        )
        assert (
            stored.status == "already_saved"
            and stored.result_id == rid
            and stored.gateway == gateway
        )
        assert stored.result().model_dump() == RESULTS[0]
        assert (
            stored.provider == "offline"
            and stored.simulated
            and stored.model == "synthetic-small"
        )
    finally:
        await tx.rollback()
        await db.close()
