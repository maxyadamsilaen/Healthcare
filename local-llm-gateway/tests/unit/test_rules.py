import asyncio
import random
import shutil
from decimal import Decimal
from unittest.mock import AsyncMock, Mock

import pytest
import yaml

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


def test_settings(env, tmp_path, monkeypatch):
    cfg = Settings()
    assert cfg.mode == "offline"
    reg, keys, secrets = cfg.load()
    assert set(secrets) == {"MOCK_A", "MOCK_B"}
    client = authenticate(keys, "Bearer test-CLIENT_A_KEY")
    assert client.id == "client-a"
    client.active = False
    for key in ["", "Bearer test-CLIENT_A_KEY", "invalid"]:
        with pytest.raises(Fault) as e:
            authenticate(keys, key)
        assert e.value.status == 401
    shutil.copytree("config", tmp_path / "c")
    cfg = Settings(config_dir=tmp_path / "c")
    file = cfg.config_dir / "clients.example.yaml"
    with file.open("a") as f:
        f.write(
            "- {id: third, key: THIRD, active: true, aliases: [chat-auto], audit: false}\n"
        )
    with pytest.raises(ValueError):
        cfg.load()
    monkeypatch.setenv("THIRD", "test-CLIENT_A_KEY")
    with pytest.raises(ValueError):
        cfg.load()
    monkeypatch.setenv("THIRD", "thirdkey")
    assert cfg.load()[1]["thirdkey"].id == "third"
    file.write_text("[")
    with pytest.raises(yaml.YAMLError):
        cfg.load()
    for update in [dict(limit=0), dict(deadline=-1)]:
        with pytest.raises(ValueError):
            type(reg).model_validate(reg.model_dump() | update)
    for refs in [["chat-fast"], ["absent"], []]:
        reg.aliases["chat-fast"] = refs
        with pytest.raises(ValueError):
            validate(reg, [], {}, "offline", False, False)
    reg.aliases["chat-fast"] = ["a"]
    reg.targets.append(reg.targets[0])
    with pytest.raises(ValueError):
        validate(reg, [], {}, "offline", False, False)


def test_cost_policy(env, monkeypatch):
    cfg = Settings(mode="cloud_free", allow_cloud=True)
    with pytest.raises(ValueError):
        cfg.load()
    cfg.groq_free_confirmed = True
    reg, keys, sec = cfg.load()
    for model in ("paid", "openrouter/free:online", "unknown:free"):
        reg.targets[0].model = model
        with pytest.raises(ValueError):
            validate(reg, [], sec, "cloud_free", True, True)
    monkeypatch.delenv("GROQ_API_KEY")
    with pytest.raises(ValueError):
        cfg.load()
    reg, _, _ = Settings(mode="ollama").load()
    reg.targets[1].model = "wrong:cloud"
    with pytest.raises(ValueError):
        validate(reg, [], {}, "ollama", False, False)
    with pytest.raises(ValueError):
        validate(reg, [], {}, "offline", False, False)


class Fake:
    def __init__(self):
        self.calls = []
        self.now = 0.0
        self.actions = []

    async def sleep(self, delay):
        self.now += delay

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
            "offline",
            fake,
            Mock(),
            sec,
            lambda: fake.now,
            random.Random(1),
            fake.sleep,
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
        ({"timeout_ms": 30001}, {}, 422),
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
        t.local = False
        t.caps = []
        t.context = 500
        if status == 503:
            t.active = False
    with pytest.raises(Fault) as err:
        await r.execute()
    assert err.value.status == status and not r.e.provider.calls


@pytest.mark.parametrize(
    "action,expected",
    [
        (Fault(429, "throttled"), 2),
        (TimeoutError(), 2),
        (Fault(502, "connection"), 2),
        (Fault(502, "transient"), 2),
        (Fault(400, "provider_input"), 1),
        (Fault(502, "provider_auth"), 1),
        (ValueError(), 1),
        (Fault(429, "throttled", 32), 1),
    ],
)
async def test_retry(run, action, expected):
    r = run()
    r.e.provider.actions = [action]
    if expected == 1:
        with pytest.raises(Fault):
            await r.execute()
    else:
        await r.execute()
        assert 0.1 <= r.e.provider.now <= 0.15 and r.row["usd"] == Decimal("0.06")
    assert [c[0] for c in r.e.provider.calls] == ["a"] * expected


async def test_properties(run):
    for i in range(32):
        r = run({"retry": i % 2})
        e = r.e
        e.reg.limit = 1 + i % 4
        e.reg.targets[0].active = False
        e.reg.targets[1].priority = 3
        e.rng.seed(i)
        e.provider.actions = [Fault(502, "transient")] * 5
        with pytest.raises(Fault):
            await r.execute()
        assert 0 < len(e.provider.calls) <= e.reg.limit and all(
            t != "a" for t, _ in e.provider.calls
        )
        row = {}
        account(
            row,
            {
                "prompt_tokens": i - 10,
                "completion_tokens": i,
                "prompt_tokens_details": {"cached_tokens": i},
                "completion_tokens_details": {"reasoning_tokens": i},
            },
            e.reg.targets[0],
        )
        assert min(row.values()) >= 0
        if i >= 10:
            assert row["usd"] == Decimal((i - 10) * 3 + i * 15) / 1000000
        else:
            assert "usd" not in row
    t = e.reg.targets[0]
    t.input_rate = None
    row = {}
    account(row, None, t)
    assert row == {}
    account(row, {"prompt_tokens": 0, "completion_tokens": 1}, t)
    assert row == dict(inputs=0, outputs=1)


async def test_limits(run):
    r = run({"retry": 0})
    e = r.e
    reg = e.reg
    reg.limit = 7
    reg.failovers = reg.fallbacks = 3
    for i in range(5):
        name = f"d{i}"
        reg.targets.append(
            reg.targets[0].model_copy(
                update=dict(
                    id=name,
                    model="synthetic-small" if i < 2 else name,
                    priority=5 + i,
                    credential=name,
                )
            )
        )
        e.ready.add(name)
        e.secrets[name] = name
        reg.aliases["chat-auto"].append(name)
    e.provider.actions = [Fault(502, "transient")] * 8
    with pytest.raises(Fault):
        await r.execute()
    assert len(e.provider.calls) == 7
    assert [a["kind"] for a in r.row["attempts"]].count("failover") == 3
    for opts, order in [
        ({"fallback_strategy": "none"}, "a"),
        ({"fallback_strategy": "specified", "fallback_models": ["chat-smart"]}, "ac"),
        ({}, "abc"),
    ]:
        r = run(opts | dict(retry=0))
        r.e.provider.actions = [Fault(502, "transient")] * 6
        with pytest.raises(Fault):
            await r.execute()
        assert "".join(t for t, _ in r.e.provider.calls) == order
    r = run()
    r.e.reg.aliases["chat-auto"].append("a")
    r.e.reg.failovers = 0
    await r.execute()
    assert r.row["skips"] == {"a": "duplicate", "b": "budget"}
    r = run()
    for t in r.e.reg.targets:
        t.quota = 1
        r.e.used[t.id] = 1
    with pytest.raises(Fault) as exc:
        await r.execute()
    assert exc.value.status == 429 and not r.e.provider.calls


async def test_cancel(run):
    r = run()
    r.e.sleep = AsyncMock(side_effect=asyncio.CancelledError)
    r.e.provider.actions = [Fault(429, "throttled")]
    with pytest.raises(asyncio.CancelledError):
        await r.execute()
    assert r.row["status"] == "cancelled" and len(r.e.provider.calls) == 1
    r = run()
    r.end = 0
    with pytest.raises(Fault):
        await r.execute()
    assert not r.e.provider.calls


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
        r.e.provider.actions = [Fault(502, "connection"), stream(failure)]
        with pytest.raises(Fault) as err:
            await r.execute()
        assert err.value.code == code and [call[0] for call in r.e.provider.calls] == [
            "a",
            "a",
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
    r.e.reg.limit = 1
    r.e.provider.actions = [Fault(502, "transient")]
    with pytest.raises(Fault):
        await r.execute()
    assert len(r.e.provider.calls) == 1
    selections = []
    for text in ("Laut", "海", "Ocean"):
        r = run(extra=dict(messages=[dict(role="user", content=text)]))
        r.e.reg.targets[0].priority = 2
        await r.execute()
        selections.append(r.e.provider.calls[0][0])
        assert r.e.provider.calls[0][1]["messages"] == [dict(role="user", content=text)]
    assert selections == ["b"] * 3


def test_duplicate_principal(env):
    reg, keys, sec = Settings().load()
    with pytest.raises(ValueError):
        validate(reg, list(keys.values()) * 2, sec, "offline", False, False)
