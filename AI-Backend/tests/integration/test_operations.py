"""Cross-process invariants use distinct pools and the actual PostgreSQL constraints."""

import asyncio
import json
import time
from dataclasses import replace
from uuid import UUID, uuid4

import httpx
import pytest

from clinical.models import ClinicalNoteIn
from clinical.protocol import Correlation, Failure
from clinical.repository import Identity
from tests.integration.test_agent import EXTRACT, Decisions, Router, rows
from tests.integration.test_store import key, snapshot
from tests.support import NOTE, NOTES, PATH, RESULTS, Stub, harness, post


async def send(c, h, note=NOTE):
    return await c.post(PATH, json=note, headers=h)


def counts(r):
    return tuple(
        int(r.headers["x-" + k])
        for k in (
            "agent-model-calls",
            "extraction-attempts",
            "save-calls",
            "operation-attempts-used",
        )
    )


@pytest.mark.parametrize("limit", [1, 3, 10])
async def test_exhausted_restart(limit):
    h = key()
    stub = Decisions([{}] * 20)
    async with harness(stub, router=Router, extraction_max_attempts=limit) as (c, _):
        a = await send(c, h)
        assert counts(a) == (limit, limit, 0, limit)
        assert a.status_code == 502 and a.headers["x-operation-status"] == "EXHAUSTED"
        stub.ready = False
        again = await send(c, h)
        assert counts(again) == (0, 0, 0, limit) and again.status_code == 502
    before = len(stub.calls)
    async with harness(stub, router=Router) as (c, _):
        replay = await send(c, h)
        assert (
            replay.status_code == 502
            and replay.json()["error"]["code"] == "invalid_model_output"
        )
        assert counts(replay) == (0, 0, 0, limit) and not await rows(replay)
        conflict = await send(c, h, NOTES[0])
        assert (
            conflict.status_code == 409
            and "x-operation-attempts-used" not in conflict.headers
        )
    assert len(stub.calls) == before and len(stub.extracts) == limit


@pytest.mark.parametrize("last", [True, False])
async def test_seven_resume(last):
    h = key()
    stub = Decisions([{}] * 6 + [httpx.ReadTimeout("x")])
    async with harness(stub, router=Router) as (c, _):
        a = await send(c, h)
        assert a.status_code == 504 and counts(a) == (7, 7, 0, 7) and not await rows(a)
        assert (await send(c, h, NOTES[1])).status_code == 409
    next_stub = Decisions([{}, {}, RESULTS[0] if last else {}])
    async with harness(next_stub, router=Router, extraction_max_attempts=1) as (c, _):
        b = await send(c, h)
        assert b.status_code == (200 if last else 502)
        assert counts(b) == (3, 3, int(last), 10)
        assert ("transaction;dur=" in b.headers["server-timing"]) == last
        assert [r["latest"]["remaining"] for r in next_stub.routes] == [3, 2, 1]
        if last:
            from scripts.client import outcome

            assert outcome(b, UUID(h["Idempotency-Key"])) == ("saved", RESULTS[0])
            assert (
                b.headers["x-saved-attempts"] == "10"
                and (await rows(b))[0]["attempt_count"] == 10
            )
        assert counts(await send(c, h)) == (0, 0, 0, 10)


async def test_final_timeout_and_router_timeout():
    for stub, limit, expected in [
        (Decisions([httpx.ReadTimeout("x")]), 1, (1, 1, 0, 1)),
        (
            Decisions([{}], [json.dumps({"action": EXTRACT}), httpx.ReadTimeout("x")]),
            10,
            (2, 1, 0, 1),
        ),
    ]:
        h = key()
        async with harness(stub, router=Router, extraction_max_attempts=limit) as (
            c,
            _,
        ):
            r = await send(c, h)
            assert r.status_code == 504 and counts(r) == expected and not await rows(r)
            if limit == 1:
                replay = await send(c, h)
                assert replay.status_code == 504 and counts(replay) == (0, 0, 0, 1)
                assert (
                    replay.headers["x-operation-status"] == "SPENT"
                    and replay.json()["error"]["code"] == "gateway_timeout"
                )


async def expire(repo, owner):
    async with repo.connection() as db:
        await db.execute(
            "UPDATE clinical.extraction_operations SET lease_until=clock_timestamp()-interval '1 second' WHERE principal_id=$1 AND operation_id=$2",
            owner.principal,
            owner.operation,
        )


async def test_worker_death_last_slot():
    async with harness(Stub()) as (_, a), harness(Stub()) as (_, b):
        left, right = [app.state.extractor.repo for app in (a, b)]
        assert left.pool is not right.pool
        s = snapshot(left)
        old = Correlation.fresh()
        await left.claim(s.owner, old)
        for _ in range(9):
            await left.reserve(s.owner, old)
        await expire(left, s.owner)
        barrier = asyncio.Barrier(2)

        async def take(repo):
            ids = Correlation.fresh()
            await barrier.wait()
            try:
                await repo.claim(s.owner, ids)
                await repo.reserve(s.owner, ids)
                return ids
            except Failure as e:
                assert e.status == 429
                return None

        winners = [i for i in await asyncio.gather(take(left), take(right)) if i]
        (winner,) = winners
        assert winner.used == 10
        for ids in (old, winner):
            with pytest.raises(Failure):
                await left.reserve(s.owner, ids)
        with pytest.raises(Failure):
            await left.save(
                replace(s, attempts=9, execution=old.execution),
                time.monotonic() + 5,
                time.monotonic,
            )
        assert await right.find(s.owner) is None
        await right.save(
            replace(s, attempts=10, execution=winner.execution),
            time.monotonic() + 5,
            time.monotonic,
        )
        assert (await left.find(s.owner)).attempts == 10


async def test_uncertain_crash():
    async with harness(Stub(), extraction_max_attempts=1) as (_, app):
        repo = app.state.extractor.repo
        owner = snapshot(repo).owner
        ids = Correlation.fresh()
        await repo.claim(owner, ids)
        await repo.reserve(owner, ids)
        await expire(repo, owner)
        for _ in range(2):
            with pytest.raises(Failure) as failure:
                await repo.claim(owner, Correlation.fresh())
            assert failure.value.code == "quota_uncertain" and not await repo.find(
                owner
            )


@pytest.mark.parametrize("after", [True, False])
async def test_cancel_boundary(monkeypatch, after):
    h = key()
    stub = Stub()
    async with harness(stub) as (c, a), harness(stub) as (other, b):
        repo = a.state.extractor.repo
        original = repo.reserve
        hit = asyncio.Event()

        async def pause(owner, ids):
            if after:
                await original(owner, ids)
            hit.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(repo, "reserve", pause)
        t = asyncio.create_task(send(c, h))
        await hit.wait()
        assert (await send(c, h, NOTES[0])).status_code == 409
        assert (await send(other, h, NOTES[0])).status_code == 409
        duplicate = await send(other, h)
        assert duplicate.status_code == 429 and duplicate.headers["retry-after"] == "2"
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        assert not stub.posts
        r = await send(other, h)
        assert r.status_code == 200 and counts(r) == (0, 1, 1, 1 + int(after))
        assert len(await rows(r)) == 1


async def test_fatal_replay():
    h = key()
    stub = Decisions([], ['{"action":"save_result"}'])
    async with harness(stub, router=Router) as (c, _):
        for _ in range(2):
            r = await send(c, h)
            assert r.status_code == 502 and r.headers["x-operation-status"] == "FATAL"
        assert len(stub.posts) == 1 and not await rows(r)


async def test_five_steered():
    stub = Decisions([RESULTS[0], RESULTS[1], "{}", "{}", *RESULTS[2:]])
    async with harness(stub, router=Router) as (c, _):
        replies = [await post(c, note) for note in NOTES]
    assert [counts(r) for r in replies] == [(n, n, 1, n) for n in (1, 1, 3, 1, 1)]
    assert len(stub.routes) == len(stub.extracts) == 7
    assert len({UUID(r.headers["x-result-id"]) for r in replies}) == 5


async def test_snapshot_integrity():
    from clinical.extraction import Operation

    async with harness(Stub()) as (_, app):
        ex = app.state.extractor
        ids = Correlation.fresh()
        note = ClinicalNoteIn(**NOTE)
        owner = Identity.bind(ex.gateway.cfg, note, ids.operation)
        await ex.repo.claim(owner, ids)
        op = Operation(ex, note, owner, ids, ex.clock() + 55)
        await op.extract_once()
        for changes in (
            dict(execution=uuid4()),
            dict(schema="other"),
            dict(mode="ollama"),
            dict(document="{}"),
            dict(owner=replace(owner, operation=uuid4())),
        ):
            op.snapshot = replace(op.validated, **changes)
            with pytest.raises(Failure):
                await op.persist_validated_snapshot()
        assert not ids.saves and not await ex.repo.find(owner)


async def test_upstream_500_requires_explicit_resumption():
    h = key()
    stub = Stub()
    stub.response = httpx.Response(500)
    async with harness(stub) as (c, _):
        first = await send(c, h)
        assert first.status_code == 502 and counts(first) == (0, 1, 0, 1)
        assert first.headers["x-operation-status"] == "INTERRUPTED"
        stub.response = None
        final = await send(c, h)
        assert final.status_code == 200 and counts(final) == (0, 1, 1, 2)


async def test_runtime_grant_mismatch(monkeypatch):
    stub = Stub()
    async with harness(stub) as (c, app):
        repo = app.state.extractor.repo
        monkeypatch.setattr(repo, "user", "wrong_runtime")
        assert (await post(c)).status_code == 503
        assert not stub.calls


async def test_waiter_does_not_restart_interruption():
    async with harness(Stub()) as (_, app):
        repo = app.state.extractor.repo
        owner = snapshot(repo).owner
        ids = Correlation.fresh()
        await repo.claim(owner, ids)
        await repo.reserve(owner, ids)
        await repo.interrupt(owner, ids, Failure(504, "gateway_timeout"))
        with pytest.raises(Failure) as error:
            await repo.claim(owner, Correlation.fresh(), waiting=True)
        assert error.value.status == 504
        new = Correlation.fresh()
        await repo.claim(owner, new)
        assert new.used == 1 and new.state == "ACTIVE"
