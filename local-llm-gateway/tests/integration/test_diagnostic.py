"""Exercise the locked LiteLLM and OpenAI SDKs with intercepted HTTPS requests."""

import asyncio
import json

import httpx
import pytest

from gateway.domain.contracts import Fault, Request
from gateway.domain.policy import BASES, MODELS
from gateway.infrastructure.sdk import Adapter
from gateway.infrastructure.settings import Settings
from tests.unit.test_regression import ORDER, formatted


def configured(monkeypatch, mode, handle, limit=None):
    monkeypatch.setenv("LLM_PROVIDER", mode)
    monkeypatch.setenv("OPENAI_ENABLED", "true")
    monkeypatch.setenv(
        mode.upper() + "_API_KEY", ("sk-" if mode == "openai" else "") + "SENTINEL"
    )
    monkeypatch.delenv(
        "GEMINI_API_KEY" if mode == "openai" else "OPENAI_API_KEY", raising=False
    )
    cfg = Settings()
    reg, _, sec = cfg.load()
    assert not cfg.problem and len(sec) == 1
    return reg.targets[0], Adapter(mode, sec, httpx.MockTransport(handle), limit)


def reply(mode):
    return dict(
        id="id",
        object="chat.completion",
        created=1,
        model=MODELS[mode],
        choices=[
            dict(
                index=0,
                finish_reason="stop",
                message=dict(role="assistant", content="{}"),
            )
        ],
    )


@pytest.mark.parametrize("mode", list(MODELS))
@pytest.mark.parametrize("limit", [48, 512])
async def test_wire(env, monkeypatch, mode, limit):
    calls = []

    def handle(req):
        calls.append(req)
        return httpx.Response(200, json=reply(mode))

    t, adapter = configured(monkeypatch, mode, handle, 1)
    payload = Request.model_validate(
        formatted(ORDER) | dict(max_tokens=limit)
    ).payload()
    try:
        result = await adapter.complete(t, payload, 45)
        assert result["usage"] is None
        with pytest.raises(Fault) as exc:
            await adapter.complete(t, payload, 45)
        assert exc.value.code == "session_budget"
    finally:
        await adapter.close()
    (req,) = calls
    assert str(req.url) == BASES[mode] + "/chat/completions" and req.method == "POST"
    assert (
        req.headers["authorization"]
        == "Bearer " + ("sk-" if mode == "openai" else "") + "SENTINEL"
    )
    assert not any(k.startswith(("x-", "openai-")) for k in req.headers)
    body = json.loads(req.content)
    assert (
        body["model"] == MODELS[mode]
        and body["response_format"] == payload["response_format"]
    )
    assert "gateway_options" not in body and body["messages"] == payload["messages"]
    if mode == "gemini":
        assert (
            body["max_tokens"] == limit
            and not {"max_completion_tokens", "reasoning_effort"} & body.keys()
        )
    else:
        assert (
            body["max_completion_tokens"] == limit
            and body["reasoning_effort"] == "none"
            and "max_tokens" not in body
        )


@pytest.mark.parametrize("mode", list(MODELS))
@pytest.mark.parametrize(
    "case",
    [
        400,
        401,
        403,
        404,
        429,
        500,
        503,
        307,
        "invalid",
        "cut",
        "refusal",
        "safety",
        "safety_flag",
        "duplicate",
        "unexpected_call",
        "bad_usage",
        "model",
        "empty",
        "timeout",
        "cancel",
        "connection",
        "length",
    ],
)
async def test_failure(env, monkeypatch, mode, case, caplog):
    seen = []

    def handler(req):
        seen.append(req.url)
        if case == "cancel":
            raise asyncio.CancelledError()
        if case == "timeout":
            raise httpx.ReadTimeout("SENTINEL")
        if case == "connection":
            raise httpx.ConnectError("SENTINEL")
        if isinstance(case, int):
            return httpx.Response(
                case,
                headers={"Retry-After": "9", "Location": "https://example.invalid/"},
                json={"error": {"message": "SENTINEL"}},
            )
        if case in ("invalid", "cut"):
            return httpx.Response(
                200, text="not-json" if case == "invalid" else '{"choices":['
            )
        data = reply(mode)
        choice = data["choices"][0]
        if case == "refusal":
            choice["message"]["refusal"] = "SENTINEL"
        if case == "duplicate":
            return httpx.Response(
                200, content=b'{"model":"other",' + json.dumps(data).encode()[1:]
            )
        if case == "safety_flag":
            data["promptFeedback"] = {"blockReason": "SAFETY"}
        if case == "unexpected_call":
            choice["message"]["tool_calls"] = [{"id": "test"}]
        if case == "bad_usage":
            data["usage"] = {"prompt_tokens": True}
        if case == "safety":
            choice["finish_reason"] = "content_filter"
        if case == "model":
            data["model"] = "unapproved"
        if case == "empty":
            data["choices"] = []
        if case == "length":
            choice["finish_reason"] = "length"
        return httpx.Response(200, json=data)

    t, adapter = configured(monkeypatch, mode, handler)
    args = t, Request.model_validate(formatted(ORDER)).payload(), 45
    try:
        if case == "length":
            assert (await adapter.complete(*args))["choices"][0][
                "finish_reason"
            ] == "length"
        elif case == "cancel":
            with pytest.raises(asyncio.CancelledError):
                await adapter.complete(*args)
        else:
            with pytest.raises(Fault) as err:
                await adapter.complete(*args)
            assert err.value.status == {400: 400, 429: 429, "timeout": 504}.get(
                case, 502
            )
            if case == 429:
                assert err.value.delay == 9
            assert "SENTINEL" not in str(err.value)
    finally:
        await adapter.close()
    assert [str(u) for u in seen] == [BASES[mode] + "/chat/completions"]
    assert "SENTINEL" not in caplog.text


@pytest.mark.parametrize(
    "mode,enabled,key",
    [
        ("gemini", "false", "dummy"),
        ("gemini", "true", "sk-wrong"),
        ("gemini", "true", ""),
        ("openai", "false", "sk-dummy"),
        ("openai", "true", "wrong"),
        ("openai", "true", ""),
    ],
)
def test_missing_credentials(env, monkeypatch, mode, enabled, key):
    monkeypatch.setenv("LLM_PROVIDER", mode)
    monkeypatch.setenv(
        "GEMINI_FREE_TIER_CONFIRMED" if mode == "gemini" else "OPENAI_ENABLED", enabled
    )
    monkeypatch.setenv(mode.upper() + "_API_KEY", key)
    cfg = Settings()
    assert not cfg.load()[2] and cfg.problem


async def test_health_is_not_inference(lab):
    status = (await lab.a.get(lab.url[:-3] + "/health/readiness")).json()
    assert status["processing"] == "cloud" and status["access"] == "simulated"
    assert status["simulated"] is True and status["ready"] is True
    await lab.a.get("/models")
    assert not lab.m.calls


async def test_ten_send_budget(env, monkeypatch):
    sent = []

    def handle(req):
        sent.append(req.url.host)
        return httpx.Response(200, json=reply("gemini"))

    t, adapter = configured(monkeypatch, "gemini", handle, 10)
    payload = Request.model_validate(formatted(ORDER)).payload()
    try:
        for _ in range(10):
            await adapter.complete(t, payload, 45)
        with pytest.raises(Fault) as err:
            await adapter.complete(t, payload, 45)
        assert (
            err.value.code == "session_budget"
            and sent == ["generativelanguage.googleapis.com"] * 10
        )
    finally:
        await adapter.close()


def test_env_flow(env, tmp_path, monkeypatch):
    import os

    from scripts.doctor import configure

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-ignored")
    monkeypatch.delenv("GEMINI_FREE_TIER_CONFIRMED")
    config = tmp_path / ".env"
    config.write_text(
        "GEMINI_API_KEY=dummy\nGEMINI_FREE_TIER_CONFIRMED=true\nOPENAI_API_KEY=sk-ignored\n"
    )
    configure()
    assert "OPENAI_API_KEY" not in os.environ
    assert Settings().load()[2] == {"GEMINI_API_KEY": "dummy"}
    config.write_text("LLM_REQUIRE_LOCAL_PROCESSING=true\n")
    with pytest.raises(SystemExit):
        configure()


@pytest.mark.parametrize("mode", list(MODELS))
async def test_block_cross_origin(env, monkeypatch, mode):
    from gateway.infrastructure.sdk import active

    hits = []
    t, adapter = configured(monkeypatch, mode, lambda req: hits.append(req))
    other = "gemini" if mode == "openai" else "openai"
    try:
        for url in (
            BASES[other] + "/chat/completions",
            "https://example.invalid/chat/completions",
            BASES[mode] + "/models",
        ):
            token = active.set({"sent": False})
            try:
                with pytest.raises(httpx.ConnectError):
                    await adapter.http.post(
                        url,
                        headers={
                            "Authorization": "Bearer " + adapter.secrets[t.credential]
                        },
                    )
            finally:
                active.reset(token)
        assert not hits and adapter.wire.sent == 0
    finally:
        await adapter.close()


@pytest.mark.parametrize(
    "patch", [{}, {"expected_provider": "openai"}, {"expected_model": "changed"}]
)
async def test_pinned_after_readiness(lab, patch):
    from tests.conftest import MIN, PATH

    ready = (await lab.a.get(lab.url[:-3] + "/health/readiness")).json()
    opts = (
        dict(expected_provider=ready["provider"], expected_model=ready["model"]) | patch
    )
    r = await lab.a.post(PATH, json=MIN | dict(gateway_options=opts))
    assert r.status_code == (409 if patch else 200)
    assert len(lab.m.calls) == int(not patch)
    if patch:
        assert r.json()["error"]["code"] == "target_mismatch"


async def test_changed_target(lab):
    from tests.conftest import MIN, PATH

    ready = (await lab.a.get(lab.url[:-3] + "/health/readiness")).json()
    lab.s.reg.targets[0].provider = "openai"
    response = await lab.a.post(
        PATH, json=MIN | dict(gateway_options=dict(expected_provider=ready["provider"]))
    )
    assert response.status_code == 409 and not lab.m.calls


async def test_blank_completion(env, monkeypatch):
    seen = []

    def send(req):
        seen.append(req.url)
        data = reply("gemini")
        data["choices"][0]["message"]["content"] = "  "
        return httpx.Response(200, json=data)

    t, adapter = configured(monkeypatch, "gemini", send)
    try:
        with pytest.raises(Fault, match="provider_protocol"):
            await adapter.complete(
                t, Request.model_validate(formatted(ORDER)).payload(), 45
            )
        assert len(seen) == 1
    finally:
        await adapter.close()
