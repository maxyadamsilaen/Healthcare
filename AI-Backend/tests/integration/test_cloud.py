import httpx
import pytest

from clinical.config import MODELS
from clinical.demo import permitted
from clinical.models import ClinicalNoteIn
from tests.integration.test_agent import Decisions, Router, rows
from tests.integration.test_operations import counts, send
from tests.integration.test_store import key
from tests.support import NOTE, NOTES, RESULTS, Stub, harness, post


@pytest.mark.parametrize(
    "field,value",
    [("text", "synthetic change"), ("language", "de-AT"), ("id", "other")],
)
async def test_manifest(field, value):
    assert all(permitted(ClinicalNoteIn(**n)) for n in NOTES)
    stub = Stub()
    async with harness(stub, allow=permitted, router=Router) as (c, _):
        res = await post(c, NOTE | {field: value})
        assert res.status_code == 403 and not stub.calls and not await rows(res)


@pytest.mark.parametrize("step", [1, 2])
async def test_rate_limit(step):
    stub = Decisions([RESULTS[0]])

    async def respond(req):
        if len(stub.posts) == step:
            return httpx.Response(429, headers={"retry-after": "7"})
        return await stub.respond(req)

    stub.response = respond
    async with harness(stub, router=Router) as (c, _):
        response = await post(c)
        assert response.status_code == 429 and response.headers["retry-after"] == "7"
        assert counts(response) == (1, step - 1, 0, step - 1)
        assert len(stub.posts) == step and not await rows(response)


async def test_switch_origin_after_restart():
    saved, interrupted = key(), key()
    first = Decisions([RESULTS[0], httpx.ReadTimeout("timeout")])
    async with harness(first, router=Router) as (c, _):
        original = await send(c, saved)
        assert original.status_code == 200
        assert (await send(c, interrupted)).status_code == 504
    second = Stub()
    second.mode = "openai"
    second.ready = False
    async with harness(second, router=Router, llm_expected_gateway_mode="openai") as (
        c,
        _,
    ):
        replay = await send(c, saved)
        assert replay.status_code == 200 and counts(replay) == (0, 0, 0, 1)
        assert (
            replay.json() == original.json()
            and replay.headers["x-provider"] == "gemini"
        )
        assert replay.headers["x-provider-model"] == MODELS["gemini"]
        assert replay.headers["x-result-id"] == original.headers["x-result-id"]
        conflict = await send(c, interrupted)
        assert (
            conflict.status_code == 409
            and conflict.json()["error"]["code"] == "operation_origin_conflict"
        )
        assert counts(conflict) == (0, 0, 0, 1) and not await rows(conflict)
        assert (await send(c, interrupted, NOTES[0])).json()["error"][
            "code"
        ] == "idempotency_conflict"
        assert not second.calls


@pytest.mark.parametrize("mode", list(MODELS))
async def test_both_cloud_contracts(mode):
    stub = Decisions([RESULTS[0]])
    stub.mode = mode
    async with harness(
        stub, router=Router, llm_expected_gateway_mode=mode, allow=permitted
    ) as (c, _):
        r = await post(c, NOTES[0])
        assert r.status_code == 200 and counts(r) == (1, 1, 1, 1)
        (row,) = await rows(r)
        assert row["model"] == r.headers["x-provider-model"] == MODELS[mode]
        assert row["provider"] == r.headers["x-provider"] == mode
        assert row["simulated"] and r.headers["x-simulated"] == "true"
        assert r.headers["x-action-sources"] == "model_selected,policy_enforced"


def test_demo_preflight_and_rate_limit():
    import json
    from pathlib import Path

    import httpx

    from scripts.client import approved, process

    notes = approved(Path("tests/synthetic.json").read_bytes())
    assert len(notes) == 5
    with pytest.raises(ValueError):
        approved(json.dumps([notes[0], notes[1] | {"text": "changed"}]).encode())
    with pytest.raises(ValueError):
        approved(b'{"id":1,"id":2}')
    with httpx.Client(
        base_url="http://127.0.0.1",
        transport=httpx.MockTransport(lambda request: httpx.Response(429)),
    ) as client:
        assert len(process(client, enumerate(notes, 1))) == 1
