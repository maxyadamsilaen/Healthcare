import json
import random
from unittest.mock import Mock

import httpx
import pytest

from gateway.domain.contracts import Fault, Request
from gateway.infrastructure.settings import Settings
from gateway.usecase.engine import Engine, Run
from tests.conftest import MIN
from tests.fixtures.provider import fixture

ORDER = {
    "type": "object",
    "additionalProperties": False,
    "required": ["lines"],
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "code": {"type": ["string", "null"]},
                    "color": {"type": "string", "enum": ["red", "blue"]},
                    "amount": {"type": "integer"},
                },
                "required": ["color", "code", "amount"],
                "additionalProperties": False,
            },
        }
    },
}


def formatted(schema):
    return MIN | dict(
        response_format=dict(
            type="json_schema",
            json_schema={"name": "order", "strict": True, "schema": schema},
        )
    )


async def test_nested_fixture():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=fixture()), base_url="http://127.0.0.1"
    ) as client:
        result = (
            await client.post("/v1/chat/completions", json=formatted(ORDER))
        ).json()
        assert json.loads(result["choices"][0]["message"]["content"]) == {
            "lines": [dict(code="demo", color="red", amount=1)]
        }


def engine(env):
    reg, keys, sec = Settings().load()
    e = Engine(
        reg, "offline", Mock(), Mock(), sec, lambda: 0, random.Random(10), Mock()
    )
    return e, next(iter(keys.values()))


def test_start_empty(env):
    e, _ = engine(env)
    assert e.ready == set()


async def test_bytes_not_tokens(env):
    from unittest.mock import AsyncMock

    e, c = engine(env)
    e.ready = {"a"}
    e.reg.targets[0].context = 4096
    e.provider.complete = AsyncMock(return_value={"choices": []})
    req = Request.model_validate(
        formatted(ORDER)
        | dict(
            messages=[
                dict(role="system", content="Beschreibung " * 210),
                dict(role="user", content="Größe 🍏" * 90),
            ],
            max_tokens=512,
        )
    )
    assert len(json.dumps(req.payload()).encode()) > 4096
    await Run(e, c, req, "id").execute()
    assert e.provider.complete.await_count == 1


def test_fast_profile(env):
    reg, _, _ = Settings(mode="ollama", profile="fast").load()
    assert [t.model for t in reg.targets if t.active] == ["gemma3:4b"]
    assert reg.aliases["chat-fast"] == ["small"]


async def test_too_long(env):
    e, c = engine(env)
    e.ready = {"a"}
    e.reg.targets[0].context = 4096
    req = Request.model_validate(
        MIN | dict(messages=[dict(role="user", content="abc " * 5000)])
    )
    with pytest.raises(Fault) as exc:
        await Run(e, c, req, "id").execute()
    assert exc.value.code == "context_length_exceeded"
    e.provider.complete.assert_not_called()


@pytest.mark.parametrize(
    "kind,expected",
    [
        ("number", 1.5),
        ("boolean", True),
        ("null", None),
        (["null", "string"], None),
        (["string", "null"], "demo"),
    ],
)
def test_sample_types(kind, expected):
    from tests.fixtures.sample import example

    assert json.loads(example({"type": kind})) == expected


def test_sample_limits():
    from tests.fixtures.sample import example

    arr = dict(type="array", items={"type": "string"})
    assert json.loads(example(arr | dict(maxItems=0))) == []
    assert len(json.loads(example(arr | dict(minItems=2)))) == 2
    for spec in [
        arr | dict(minItems=17),
        arr | dict(minItems=3, maxItems=1),
        {"$ref": "file:///invalid"},
        {"type": "string", "enum": ["x" * 32769]},
    ]:
        with pytest.raises(ValueError):
            example(spec)


async def test_boundary_and_fallback(env):
    from unittest.mock import AsyncMock

    from gateway.domain.contracts import token_budget
    from tests.conftest import TOOL

    e, c = engine(env)
    e.ready = {"a", "c"}

    def count(t, r, material):
        assert material.count("never_run") == 1 and "max_tokens" not in material
        return 100

    e.counter = count
    req = Request.model_validate(MIN | dict(model="chat-auto", tools=[TOOL]))
    assert token_budget(None, req, req.input_material(), count) == 398
    e.provider.complete = AsyncMock(return_value={"choices": []})
    e.reg.targets[0].context = 398
    await Run(e, c, req, "x").execute()
    e.reg.targets[0].context = 397
    await Run(e, c, req, "y").execute()
    assert [a.args[0].id for a in e.provider.complete.await_args_list] == ["a", "c"]
    e.ready = {"a"}
    with pytest.raises(Fault) as error:
        await Run(e, c, req, "z").execute()
    assert error.value.code == "context_length_exceeded"
    assert e.provider.complete.await_count == 2


def test_server_profile(env):
    assert Settings(isolated_lab=True).urls() == {
        "fixture": "http://127.0.0.1:18111/v1"
    }
    with pytest.raises(ValueError):
        Settings(mode="offline", profile="fast").load()


def test_default_reserve():
    from gateway.domain.contracts import token_budget

    inputs = []
    for maximum in (None, 256, 512):
        req = Request.model_validate(MIN | dict(max_tokens=maximum))
        inputs.append(token_budget(None, req, req.input_material()))
    assert inputs[0] == inputs[1] and inputs[2] - inputs[1] == 256
