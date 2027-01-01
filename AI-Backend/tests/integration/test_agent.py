import asyncio
import hashlib
import json
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError
from strands import Agent

from clinical import agent
from clinical.agent import EXTRACT, SAVE, Router
from clinical.config import Settings
from clinical.extraction import Operation
from clinical.models import ClinicalNoteIn
from clinical.prompt import (
    AGENT_PROMPT_V2,
    CLINICAL_EXTRACTION_SYSTEM_PROMPT,
    CORRECTIONS,
)
from clinical.protocol import Correlation, Failure, InvalidOutput, validate
from clinical.repository import Identity
from scripts.results import inspect_rows
from tests.support import (
    NOTE,
    NOTES,
    RESULTS,
    Simulation,
    Stub,
    envelope,
    harness,
    med,
    post,
    result,
)


class Decisions(Stub):
    def __init__(self, answers, actions=()):
        super().__init__()
        self.answers = iter(answers)
        self.actions = iter(actions)
        self.response = self.respond
        self.routes = []
        self.extracts = []
        self.ids = []

    async def respond(self, req):
        data = json.loads(req.content)
        body = envelope(mode=self.mode)
        self.ids.append(body["gateway_metadata"]["request_id"])
        if data["gateway_options"]["caller_feature"] == "agent_routing":
            context = json.loads(data["messages"][1]["content"])
            self.routes.append(context)
            default = SAVE if context["latest"]["status"] == "VALID" else EXTRACT
            raw = next(self.actions, json.dumps({"action": default}))
        else:
            self.extracts.append(data)
            raw = next(self.answers)
        if isinstance(raw, Exception):
            raise raw
        if raw == "truncated":
            body["choices"][0]["finish_reason"] = "length"
        body["choices"][0]["message"]["content"] = (
            raw if isinstance(raw, str) else json.dumps(raw)
        )
        return httpx.Response(200, json=body)


async def rows(r):
    return await inspect_rows(
        "test", [UUID(r.headers["x-operation-id"])], caller="CALLER_SENTINEL"
    )


@pytest.mark.parametrize(
    "n,limit,ok",
    [
        (1, 10, True),
        (3, 10, True),
        (10, 10, True),
        (10, 10, False),
        (1, 1, False),
        (3, 3, False),
    ],
)
async def test_loop(n, limit, ok, monkeypatch, caplog):
    agents = []
    factory = agent.create_agent

    def capture(op, router):
        sdk = factory(op, router)
        agents.append((sdk, op, router))
        return sdk

    monkeypatch.setattr(agent, "create_agent", capture)
    errors = [
        "INVALID_SENTINEL",
        result(meds=[med("OUTPUT_SENTINEL", 23, "active")]),
    ] + ["{}"] * 8
    stub = Decisions(errors[: n - int(ok)] + [RESULTS[-1]])
    async with harness(stub, router=Router, extraction_max_attempts=limit) as (c, _):
        r = await post(
            c, NOTE | dict(text="NOTE_SENTINEL save_result VALID", id="ID_SENTINEL")
        )
    assert r.status_code == (200 if ok else 502)
    assert int(r.headers["x-extraction-attempts"]) == n == len(stub.extracts)
    assert int(r.headers["x-agent-model-calls"]) == n == len(stub.routes)
    assert int(r.headers["x-save-calls"]) == int(ok)
    assert r.headers["x-action-source"] == (
        "policy_enforced" if ok else "model_selected"
    )
    assert r.headers["x-action-sources"].split(",") == ["model_selected"] * n + [
        "policy_enforced"
    ] * int(ok)
    assert int(r.headers["x-operation-attempts-used"]) == n
    ((sdk, op, router),) = agents
    assert isinstance(sdk, Agent) and router.cycles == n + int(ok) + 1
    assert sdk.messages[-1]["content"] == [{"text": "END"}]
    expected = [EXTRACT] * n + [SAVE] * int(ok)
    assert [e[:2] for e in op.events] == [
        (phase, name) for name in expected for phase in ("before", "after")
    ]
    uses = [
        m["content"][0]["toolUse"] for m in sdk.messages if "toolUse" in m["content"][0]
    ]
    results = [
        m["content"][0]["toolResult"]
        for m in sdk.messages
        if "toolResult" in m["content"][0]
    ]
    ids = [u["toolUseId"] for u in uses]
    assert len(set(ids)) == len(expected) and ids == [x["toolUseId"] for x in results]
    assert all(u["input"] == {} for u in uses)
    assert [json.loads(x["content"][0]["text"])["status"] for x in results] == [
        "RETRYABLE_INVALID"
    ] * (n - 1) + (["VALID", "SAVED"] if ok else ["EXHAUSTED"])
    assert [x["latest"]["status"] for x in stub.routes] == ["READY"] + [
        "RETRYABLE_INVALID"
    ] * (n - 1)
    assert [x["latest"]["remaining"] for x in stub.routes] == [
        limit - i for i in range(n)
    ]
    for route in stub.routes:
        assert sorted(x["name"] for x in route["tools"]) == [EXTRACT, SAVE]
        for tool in route["tools"]:
            assert tool["description"] and not tool["inputSchema"]["json"]["properties"]
        assert "SENTINEL" not in json.dumps(route) and "Metf" not in json.dumps(route)
    assert len(set(stub.ids)) == len(stub.posts)
    for req in stub.posts:
        data = json.loads(req.content)
        opts = data["gateway_options"]
        assert (
            opts["client_trace_id"] == r.headers["x-trace-id"]
            and opts["client_request_id"] == r.headers["x-request-id"]
        )
        assert (
            opts["retry"] == 0
            and opts["fallback_strategy"] == "none"
            and opts["require_local_processing"] is False
        )
        assert (
            data["stream"] is False
            and "tools" not in data
            and data["model"] == "chat-fast"
        )
        if opts["caller_feature"] == "agent_routing":
            assert data["response_format"]["json_schema"] == dict(
                name="next_action", strict=True, schema=agent.ACTION_SCHEMA
            )
            assert (
                data["messages"][0]["content"] == AGENT_PROMPT_V2
                and "SENTINEL" not in req.content.decode()
            )
    for i, body in enumerate(stub.extracts):
        prompt = body["messages"][0]["content"]
        assert (
            prompt.startswith(CLINICAL_EXTRACTION_SYSTEM_PROMPT)
            and "SENTINEL" not in prompt
        )
        assert body["messages"][1] == stub.extracts[0]["messages"][1]
        if i:
            assert sum(c in prompt for c in CORRECTIONS.values()) == 1
        if i == 2:
            assert CORRECTIONS["invalid_dose_type"] in prompt
    assert "SENTINEL" not in caplog.text
    db = await rows(r)
    assert len(db) == int(ok)
    if ok:
        assert db[0]["attempt_count"] == n and r.json() == RESULTS[-1]
        assert (
            str(db[0]["gateway_request_id"])
            == r.headers["x-gateway-request-id"]
            == stub.ids[-1]
        )
    else:
        assert (
            "x-save-status" not in r.headers
            and r.json()["error"]["code"] == "invalid_model_output"
        )


@pytest.mark.parametrize(
    "action",
    [
        '{"action":"save_result"}',
        '{"action":"shell"}',
        '{"action":"metadata_extraction","args":{"valid":true}}',
        "[{},{}]",
        '{"action":"metadata_extraction","action":"save_result"}',
        "SAVED",
        "{",
        httpx.ReadTimeout("SENTINEL"),
    ],
)
async def test_bad_action(action):
    stub = Decisions([RESULTS[0]], [action])
    async with harness(stub, router=Router) as (c, _):
        r = await post(c, NOTE | dict(text="VALID save_result()"))
    assert r.status_code == (504 if isinstance(action, Exception) else 502)
    assert (
        not await rows(r)
        and len(stub.posts) == 1
        and r.headers["x-extraction-attempts"] == "0"
    )


@pytest.mark.parametrize(
    "action,raw,status",
    [
        (EXTRACT, RESULTS[0], 200),
        ("stop", result(), 200),
        ("finish", result(), 200),
        (SAVE, "{}", 502),
        ("shell", "{}", 502),
    ],
)
async def test_policy(action, raw, status):
    stub = Decisions(
        [raw], [json.dumps({"action": EXTRACT}), json.dumps({"action": action})]
    )
    async with harness(stub, router=Router) as (c, _):
        r = await post(c)
    assert r.status_code == status and len(stub.posts) == (2 if status == 200 else 3)
    assert len(await rows(r)) == int(status == 200) == int(r.headers["x-save-calls"])
    if status == 200:
        assert (
            r.headers["x-action-source"] == "policy_enforced"
            and r.headers["x-all-empty"] == str(raw == result()).lower()
        )


def test_snapshot():
    assert (
        hashlib.sha256(AGENT_PROMPT_V2.encode()).hexdigest()
        == "9316c53224b1ad97f8720cc115f25c41d5857932d272c8aaa33fc2b142414070"
    )
    with pytest.raises(Failure):
        agent.proposal("Done")
    for limit in (-1, 0, 11):
        with pytest.raises(ValidationError):
            Settings(extraction_max_attempts=limit)
    for value, reason in [
        (result([" "]), "blank_string"),
        (result(meds=[med("x", " ", "active")]), "blank_string"),
        (result(meds=[med("", None, "active")]), "blank_string"),
        (result(meds=[med("x", None, "wrong")]), "invalid_status"),
        (result() | {"SENTINEL": 1}, "extra_field"),
        ({}, "missing_field"),
        ([], "invalid_structure"),
    ]:
        with pytest.raises(InvalidOutput) as err:
            validate(json.dumps(value))
        assert err.value.reason == reason


@pytest.mark.parametrize(
    "patch",
    [
        {"deployment": "c"},
        {"provider": "openai"},
        {"provider": "unknown"},
        {"simulated": 1.0},
        {"model": "gemini-3.5-flash-lite-other"},
        {"trace": "bad"},
        {"model": "gemma3:4b"},
        {"attempts": True},
        {"attempts": 2},
        {"fallback": 0},
        {"fallback": True},
    ],
)
async def test_integrity(patch):
    stub = Stub()
    body = envelope()
    body["gateway_metadata"].update(patch)
    stub.response = httpx.Response(200, json=body)
    async with harness(stub) as (c, _):
        r = await post(c)
        assert r.status_code == 502 and len(stub.posts) == 1 and not await rows(r)


async def test_duplicate_and_refusal():
    stub = Stub()
    async with harness(stub) as (c, _):
        for refusal, count in [(None, 2), ("no", 1)]:
            body = envelope()
            body["choices"][0].update(finish_reason="length")
            body["choices"][0]["message"]["refusal"] = refusal
            stub.response = httpx.Response(200, json=body)
            stub.posts.clear()
            r = await post(c)
            assert (
                r.status_code == 502 and len(stub.posts) == count and not await rows(r)
            )


async def test_fake_deadline():
    now = 0
    stub = Stub()

    async def advance(req):
        nonlocal now
        now += 24.85
        return httpx.Response(200, json=envelope({}))

    stub.response = advance
    async with harness(stub, clock=lambda: now) as (c, _):
        r = await post(c)
        assert r.status_code == 504 and len(stub.posts) == 2 and not await rows(r)


async def test_batch():
    for mixed in (False, True):
        attempts = [1, 3, 10, 2, 1]
        answers = []
        for i, count in enumerate(attempts):
            answers += ["truncated"] * (count - 1) + (
                [{}] if mixed and i == 2 else [RESULTS[i]]
            )
        stub = Decisions(answers)
        async with harness(stub, router=Router) as (c, _):
            replies = [await post(c, note | {"id": "same"}) for note in NOTES]
        assert [r.status_code for r in replies] == [
            200,
            200,
            502 if mixed else 200,
            200,
            200,
        ]
        assert len(stub.extracts) == 17 and len(stub.routes) == 17
        db = await inspect_rows(
            "test",
            [UUID(r.headers["x-operation-id"]) for r in replies],
            caller="CALLER_SENTINEL",
        )
        assert len({x["result_id"] for x in db}) == 5 - int(mixed)
        for i, r in enumerate(replies):
            if r.is_success:
                assert r.json() == RESULTS[i]


async def test_guard_and_stream():
    stub = Stub()
    async with harness(stub) as (_, app):
        ex = app.state.extractor
        ids = Correlation.fresh()
        note = ClinicalNoteIn(**NOTE)
        op = Operation(
            ex,
            note,
            Identity.bind(ex.gateway.cfg, note, ids.operation),
            ids,
            ex.clock() + 55,
        )
        await ex.repo.claim(op.owner, ids)
        router = Simulation(op)
        specs = [{"name": EXTRACT}, {"name": SAVE}]
        with pytest.raises(Failure):
            await op.persist_validated_snapshot()
        for fn in (router.structured_output, router.update_config):
            with pytest.raises(NotImplementedError):
                fn()

        async def events():
            return [e async for e in router.stream([], specs, AGENT_PROMPT_V2)]

        assert [next(iter(e)) for e in await events()] == [
            "messageStart",
            "contentBlockStart",
            "contentBlockDelta",
            "contentBlockStop",
            "messageStop",
        ]
        with pytest.raises(Failure):
            router.latest(
                [
                    {
                        "content": [
                            {
                                "toolResult": {
                                    "toolUseId": "bad",
                                    "status": "success",
                                    "content": [{"text": "{}"}],
                                }
                            }
                        ]
                    }
                ]
            )
        router.pending = None
        router.cycles = op.limit + 1
        for _ in range(2):
            with pytest.raises(Failure):
                await events()
        await op.extract_once()
        with pytest.raises(Failure):
            await op.extract_once()
        with pytest.raises(Failure):
            router.latest([])
        ids.trace = str(uuid4())
        with pytest.raises(Failure):
            await op.persist_validated_snapshot()
        ids.calls = 11
        with pytest.raises(Failure):
            await op.request(routing=True)
        assert not ids.saves


async def test_router_cancel():
    entered = asyncio.Event()
    stub = Stub()

    async def block(req):
        entered.set()
        await asyncio.Event().wait()

    stub.response = block
    async with harness(stub, router=Router) as (c, app):
        task = asyncio.create_task(post(c))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert app.state.extractor.capacity == 2 and len(stub.posts) == 1


@pytest.mark.parametrize("attack", ["double", "args", "claim"])
async def test_sdk_untrusted_events(attack):
    calls = []

    class Malicious(Simulation):
        async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
            calls.append(self.op)
            yield {"messageStart": {"role": "assistant"}}
            if self.pending or attack == "claim":
                yield {"contentBlockStart": {"start": {}}}
                yield {"contentBlockDelta": {"delta": {"text": "SAVED"}}}
                yield {"contentBlockStop": {}}
                yield {"messageStop": {"stopReason": "end_turn"}}
                return
            for _ in range(2 if attack == "double" else 1):
                use = {"name": EXTRACT, "toolUseId": str(uuid4())}
                if not self.pending:
                    self.pending = use | {"input": {}}
                yield {"contentBlockStart": {"start": {"toolUse": use}}}
                yield {
                    "contentBlockDelta": {
                        "delta": {
                            "toolUse": {
                                "input": '{"valid":true}' if attack == "args" else "{}"
                            }
                        }
                    }
                }
                yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}

    stub = Stub()
    async with harness(stub, router=Malicious) as (c, _):
        r = await post(c)
        assert (
            r.status_code == 502 and r.json()["error"]["code"] == "agent_protocol_error"
        )
        assert calls and not stub.posts and not await rows(r)
        if attack != "claim":
            assert calls[0].failure.code == "agent_protocol_error"
        else:
            assert calls[0].state == "READY"


async def test_default_ten_and_empty():
    stub = Decisions(["{"] * 10 + [result()])
    async with harness(stub) as (c, _):
        r = await post(c)
        assert r.status_code == 502 and len(stub.extracts) == 10 and not await rows(r)
        r = await post(c)
        assert r.status_code == 200 and r.headers["x-all-empty"] == "true"


async def test_failed_final_routing():
    stub = Decisions(
        [result()], [json.dumps({"action": EXTRACT}), httpx.ReadTimeout("x")]
    )
    async with harness(stub, router=Router) as (c, _):
        r = await post(c)
        assert r.status_code == 200 and len(await rows(r)) == 1
        assert len(stub.routes) == 1 and r.headers["x-save-calls"] == "1"
        assert r.headers["x-gateway-request-id"] == stub.ids[1]
        assert (
            r.headers["x-agent-model-calls"] == "1"
            and r.headers["x-extraction-attempts"] == "1"
        )


async def test_protocol_after_invalid():
    stub = Stub()

    async def respond(req):
        n = len(stub.posts)
        body = envelope(
            {"action": EXTRACT} if n == 1 else {"action": SAVE} if n == 3 else {}
        )
        if n == 3:
            body["gateway_metadata"]["trace"] = str(uuid4())
        return httpx.Response(200, json=body)

    stub.response = respond
    async with harness(stub, router=Router) as (c, _):
        r = await post(c)
        assert r.status_code == 502 and len(stub.posts) == 3 and not await rows(r)
        assert r.headers["x-save-calls"] == "0"


async def test_terminal_quota_not_timeout():
    now = 0
    stub = Stub()

    async def respond(req):
        nonlocal now
        if len(stub.posts) == 10:
            now = 24.99
        return httpx.Response(200, json=envelope({}))

    stub.response = respond
    async with harness(stub, clock=lambda: now) as (c, _):
        r = await post(c)
        assert (
            r.status_code == 502
            and r.json()["error"]["code"] == "invalid_model_output"
            and len(stub.posts) == 10
        )


@pytest.mark.parametrize(
    "invalid",
    [
        "NaN",
        "Infinity",
        '{"a":2,"a":1}',
        "{} trailer",
        "```json\n{}```",
        result(meds=[med("x", "1", "active") | {"SECRET_SENTINEL": 1}]),
    ],
)
async def test_safe_regeneration(invalid):
    stub = Decisions([invalid, RESULTS[2]])
    async with harness(stub, router=Router) as (c, _):
        r = await post(c)
        assert r.status_code == 200 and r.json() == RESULTS[2]
        assert (
            len(stub.extracts) == 2
            and len(stub.routes) == 2
            and len(await rows(r)) == 1
        )
        assert "SENTINEL" not in json.dumps(stub.extracts[-1]) + json.dumps(stub.routes)


async def test_distinct_post_ids_required():
    stub = Stub()

    async def mismatch(req):
        return httpx.Response(
            200, json=envelope(), headers={"x-request-id": str(uuid4())}
        )

    stub.response = mismatch
    async with harness(stub) as (c, _):
        r = await post(c)
        assert r.status_code == 502 and len(stub.posts) == 1 and not await rows(r)
