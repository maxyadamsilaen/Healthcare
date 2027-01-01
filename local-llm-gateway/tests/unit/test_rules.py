import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from gateway.domain.contracts import Fault, Request
from gateway.domain.policy import authenticate, validate
from gateway.infrastructure.audit import Audit, Repository
from gateway.infrastructure.settings import Settings
from gateway.usecase.engine import Engine, Run, account
from tests.conftest import MIN, SCHEMA, TOOL


@pytest.mark.parametrize(
    "extra",
    [
        {"model": ""},
        {"messages": []},
        {"messages": [{"role": "boss", "content": "x"}]},
        {"messages": [{"role": "assistant"}]},
        {"temperature": -1},
        {"max_tokens": 0},
        {"tool_choice": "required"},
        {
            "tools": [
                {
                    "type": "function",
                    "function": {"name": "f", "parameters": {"type": "array"}},
                }
            ]
        },
        {"response_format": {"type": "json_schema"}},
        {
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "a", "schema": {"type": "wrong"}},
            }
        },
        {"stream_options": {"include_usage": True}},
        *[
            {k: "fake"}
            for k in (
                "tenant_id",
                "client_id",
                "api_key",
                "api_base",
                "headers",
                "provider",
                "plugins",
            )
        ],
        *[
            dict(gateway_options=o)
            for o in [
                {"retry": 2},
                {"timeout_ms": 0},
                {"fallback_strategy": "specified"},
                {"fallback_models": ["x"]},
                {"fallback_strategy": "specified", "fallback_models": ["chat-fast"]},
                {"labels": {"x": "a " * 100}},
            ]
        ],
    ],
)
def test_invalid(extra):
    with pytest.raises(ValueError):
        Request.model_validate(MIN | extra)


@pytest.mark.parametrize(
    "mode",
    [
        "offline",
        "mock",
        "fixture",
        "ollama",
        "groq",
        "openrouter",
        "cloud_free",
        "other",
    ],
)
def test_removed(env, monkeypatch, mode):
    monkeypatch.setenv("LLM_PROVIDER", mode)
    with pytest.raises(ValueError):
        Settings()


@pytest.mark.parametrize(
    "k,v",
    [
        ("MODE", "offline"),
        ("PROFILE", "fast"),
        ("GEMINI_MODEL", "x"),
        ("LLM_REQUIRE_LOCAL_PROCESSING", "true"),
    ],
)
def test_conflict(env, monkeypatch, k, v):
    monkeypatch.setenv(k, v)
    with pytest.raises(ValueError):
        Settings()


def test_settings(env, monkeypatch):
    import os

    reg, keys, sec = Settings().load()
    clients = list(keys.values())
    assert authenticate(keys, "Bearer " + next(iter(keys))) == clients[0]
    for cs in (
        [*clients, clients[0]],
        [clients[0], clients[1].model_copy(update=dict(key=clients[0].key))],
    ):
        with pytest.raises(ValueError):
            validate(reg, cs, os.environ, "gemini")
    reg.targets[0].model = "other"
    with pytest.raises(ValueError):
        validate(reg, clients, os.environ, "gemini")
    assert list(sec) == ["GEMINI_API_KEY"]
    monkeypatch.setenv("GEMINI_API_KEY", "test-CLIENT_A_KEY")
    assert not Settings().load()[2]


class Fake:
    def __init__(self):
        self.calls = []
        self.now = 0.0
        self.actions = []

    async def complete(self, t, payload, timeout):
        self.calls.append((t.id, payload))
        if self.actions:
            action = self.actions.pop(0)
            if isinstance(action, BaseException):
                raise action
            return action
        return dict(choices=[], usage=dict(prompt_tokens=10000, completion_tokens=2000))

    open_stream = complete


@pytest.fixture
def run(env):
    def factory(opts=None, extra=None):
        reg, keys, sec = Settings().load()
        fake = Fake()
        engine = Engine(
            reg,
            "gemini",
            fake,
            Mock(),
            lambda: fake.now,
        )
        engine.ready = {t.id for t in reg.targets}
        return Run(
            engine,
            next(iter(keys.values())),
            Request.model_validate(
                MIN
                | dict(model="chat-auto", gateway_options=opts or {})
                | (extra or {})
            ),
            "id",
        )

    return factory


@pytest.mark.parametrize(
    "opts,extra,status",
    [
        ({"timeout_ms": 45001}, {}, 422),
        ({}, dict(model="CHAT-auto"), 404),
        ({}, dict(tools=[TOOL]), 400),
        ({}, dict(stream=True), 400),
        ({}, dict(response_format=SCHEMA), 400),
        ({}, dict(max_tokens=2000), 400),
        ({"require_local_processing": True}, {}, 400),
        ({}, {}, 503),
    ],
)
async def test_exclusion(run, opts, extra, status):
    r = run(opts, extra)
    for t in r.e.reg.targets:
        t.caps = []
        t.context = 500
        if status == 503:
            t.active = False
    with pytest.raises(Fault) as err:
        await r.execute()
    assert err.value.status == status and not r.e.provider.calls


@pytest.mark.parametrize(
    "opts",
    [
        {"retry": 1},
        {"fallback_strategy": "auto"},
        {"fallback_strategy": "specified", "fallback_models": ["chat-fast"]},
    ],
)
async def test_no_retry(run, opts):
    r = run(opts)
    with pytest.raises(Fault):
        await r.execute()
    assert not r.e.provider.calls


async def test_properties(run):
    for i in range(32):
        r = run()
        r.e.provider.actions = [Fault(502, "transient")] * 5
        with pytest.raises(Fault):
            await r.execute()
        assert len(r.e.provider.calls) == 1
        row = {}
        account(
            row,
            dict(
                prompt_tokens=i - 10,
                completion_tokens=i,
                prompt_tokens_details={"cached_tokens": i},
            ),
        )
        assert (
            ("inputs" in row) == (i >= 10)
            and row["cached"] == row["outputs"] == i
            and "usd" not in row
        )


@pytest.mark.parametrize(
    "exc,status",
    [(asyncio.CancelledError(), None), (RuntimeError(), 502), (TimeoutError(), 504)],
)
async def test_cancel(run, exc, status):
    r = run()
    r.e.provider.actions = [exc]
    with pytest.raises(Fault if status else asyncio.CancelledError) as failure:
        await r.execute()
    if status:
        assert failure.value.status == status
    else:
        assert r.row["status"] == "cancelled"
    assert len(r.e.provider.calls) == 1 and r.closed


async def test_locked(run):
    for n in range(8):
        r = run(extra={"stream": True})

        async def items(count):
            for _ in range(count):
                yield {"choices": [dict(delta=dict(content="字"))]}
            raise RuntimeError()

        r.e.provider.actions = [items(n)]
        if n:
            first = await r.execute()
            data = [x async for x in r.chunks(first)]
            assert len(data) == n + 1 and "error" in data[-1]
        else:
            with pytest.raises(Fault):
                await r.execute()
        assert len(r.e.provider.calls) == 1 and r.closed


async def test_workers(run):
    repo = Mock()
    repo.save = AsyncMock(side_effect=ValueError())
    log = Audit(repo, 1, 1)
    r = run()
    r.e.logger = log
    assert (await r.execute())["gateway_metadata"]["attempts"] == 1
    log.submit({})
    await log.flush()
    assert log.lost == 2
    repo.save = AsyncMock(side_effect=TimeoutError())
    log.submit({})
    await log.close()
    assert log.lost == 3 and all(t.done() for t in log.tasks)
    event = asyncio.Event()

    async def block(row):
        event.set()
        await asyncio.Event().wait()

    repo.save = block
    log = Audit(repo, 1, 1)
    log.submit({})
    await event.wait()
    await log.close(0)
    assert log.lost == 1
    c = r.client
    c.audit = False
    with pytest.raises(Fault):
        await Repository(None).detail(c, "id")
    with pytest.raises(Fault):
        await Repository(None).usage(c, *([None] * 7))


async def test_stream_boundaries(run):
    async def stream(error=None):
        if error:
            raise error
        if False:
            yield {}

    for failure, code in [(None, "unfinished_stream"), (TimeoutError(), "timeout")]:
        r = run(extra={"stream": True})
        r.e.provider.actions = [stream(failure)]
        with pytest.raises(Fault) as err:
            await r.execute()
        assert err.value.code == code and [call[0] for call in r.e.provider.calls] == [
            "gemini"
        ]
        assert r.closed and r.row["status"] == "failed"


async def test_deadline_and_priority(run):
    r = run()
    r.e.slots = asyncio.Semaphore(0)
    r.end = 0
    with pytest.raises(Fault) as err:
        await r.execute()
    assert err.value.status == 504 and not r.e.provider.calls
    r = run()
    r.e.provider.actions = [Fault(502, "transient")]
    with pytest.raises(Fault):
        await r.execute()
    assert len(r.e.provider.calls) == 1
    selections = []
    for text in ("Laut", "海", "Ocean"):
        r = run(extra=dict(messages=[dict(role="user", content=text)]))
        await r.execute()
        selections.append(r.e.provider.calls[0][0])
        assert r.e.provider.calls[0][1]["messages"] == [dict(role="user", content=text)]
    assert selections == ["gemini"] * 3
    r = run()
    r.e.clock = lambda: 100
    with pytest.raises(Fault):
        await r.execute()
