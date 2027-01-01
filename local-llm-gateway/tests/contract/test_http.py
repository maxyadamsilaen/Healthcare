import asyncio
import json

import pytest

from tests.conftest import MIN, PATH, SCHEMA, TOOL


async def test_minimal(lab):
    res = await lab.sdk.chat.completions.create(**MIN)
    assert res.model == "chat-fast" and res.gateway_metadata["simulated"]
    assert len(lab.m.calls) == 1
    headers, body = lab.m.calls[0]
    assert (
        headers["authorization"] == "Bearer test-GEMINI_API_KEY"
        and body["model"] == "gemini-3.5-flash-lite"
    )
    assert body["messages"] == MIN["messages"] and "gateway_options" not in body
    assert {m.id for m in (await lab.sdk.models.list()).data} == {
        "chat-fast",
        "chat-auto",
        "chat-smart",
    }
    assert res.usage.total_tokens == 12000


@pytest.mark.parametrize("repeat", range(3))
async def test_sse(repeat, lab):
    opts = dict(
        client_trace_id="demo-trace-001",
        client_request_id="demo-call-001",
        caller_app="sample-client",
        caller_feature="stream-test",
        fallback_strategy="none",
        require_local_processing=False,
        retry=0,
        timeout_ms=30000,
        labels={"purpose": "demo"},
    )
    stream = await lab.sdk.chat.completions.create(
        model="chat-auto",
        messages=[dict(role="user", content="Sebutkan tiga warna dalam satu kalimat.")],
        stream=True,
        stream_options={"include_usage": True},
        max_tokens=256,
        extra_body={"gateway_options": opts},
    )
    chunks = [c async for c in stream]
    assert chunks[-1].gateway_metadata["trace"] == opts["client_trace_id"]
    assert (
        len({c.id for c in chunks}) == 1
        and sum(hasattr(c, "gateway_metadata") for c in chunks) == 1
    )
    assert (
        "".join(choice.delta.content or "" for c in chunks for choice in c.choices)
        == "Contoh 🌏 gemini-3.5-flash-lite"
    )
    assert [c.usage.total_tokens for c in chunks if c.usage] == [12000]
    assert "gateway_options" not in lab.m.calls[0][1]


async def test_tools(lab):
    res = await lab.sdk.chat.completions.create(
        **MIN, tools=[TOOL], tool_choice="required"
    )
    call = res.choices[0].message.tool_calls[0]
    assert call.id == "call_1" and call.function.name == "never_run"
    assert len(lab.m.calls) == 1
    messages = [
        *MIN["messages"],
        dict(
            role="assistant",
            content=None,
            tool_calls=[call.model_dump(exclude_none=True)],
        ),
        dict(role="tool", content="ok", tool_call_id=call.id),
    ]
    await lab.sdk.chat.completions.create(model="chat-fast", messages=messages)
    assert lab.m.calls[-1][1]["messages"] == messages
    stream = await lab.sdk.chat.completions.create(**MIN, stream=True, tools=[TOOL])
    calls = [
        t
        async for c in stream
        for choice in c.choices
        for t in choice.delta.tool_calls or []
    ]
    assert (
        len(calls) == 2
        and calls[0].id == call.id
        and "".join(t.function.arguments for t in calls) == call.function.arguments
    )
    assert len(lab.m.calls) == 3
    result = await lab.sdk.chat.completions.create(**MIN, response_format=SCHEMA)
    assert json.loads(result.choices[0].message.content) == {"x": "demo"}


@pytest.mark.parametrize("action", ["empty", "first", "broken", "error"])
@pytest.mark.parametrize("repeat", range(3))
async def test_interrupt(repeat, lab, action, caplog):
    lab.m.actions.append(action)
    res = await lab.a.post(PATH, json=MIN | dict(stream=True, tools=[TOOL]))
    assert len(lab.m.calls) == 1 and "SENTINEL" not in res.text + caplog.text
    if action in ("empty", "first"):
        assert res.status_code == 502 and "error" in res.json()
    else:
        assert res.status_code == 200 and res.text.count("call_1") == 1
        assert res.text.count('"error"') == 1 and "[DONE]" not in res.text


@pytest.mark.parametrize("repeat", range(3))
async def test_disconnect(repeat, lab):
    lab.m.actions.append("pause")
    async with lab.a.stream("POST", PATH, json=MIN | dict(stream=True)) as res:
        assert "Contoh" in await anext(res.aiter_lines())
        assert not lab.m.release.is_set()
    await asyncio.wait_for(lab.m.closed.wait(), 5)
    await lab.s.audit.flush()
    detail = (await lab.a.get("/requests/" + res.headers["x-request-id"])).json()
    assert detail["status"] == "cancelled" and len(lab.m.calls) == 1


async def test_auth(lab, caplog):
    import httpx
    import openai

    async with httpx.AsyncClient(trust_env=False) as http:
        assert (await http.get(lab.url[:-3] + "/health")).json()["mode"] == "gemini"
        assert (await http.get(lab.url[:-3] + "/health/readiness")).status_code == 200
        assert (await http.get(lab.url + "/models")).status_code == 401
    lab.sdk.api_key = "SENTINEL"
    with pytest.raises(openai.AuthenticationError) as err:
        await lab.sdk.models.list()
    assert err.value.code == "invalid_key"
    for body in [
        MIN | dict(api_base="SENTINEL"),
        MIN | dict(messages=[]),
        MIN | dict(text="SENTINEL" * 34000),
    ]:
        res = await lab.a.post(PATH, json=body)
        assert res.status_code == 422 and "SENTINEL" not in res.text + caplog.text
    assert not lab.m.calls
