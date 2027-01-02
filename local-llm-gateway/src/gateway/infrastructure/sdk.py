import json
import logging
import os
import time
from contextvars import ContextVar
from email.utils import parsedate_to_datetime

import httpx

from gateway.domain.contracts import Fault
from gateway.domain.policy import BASES, MODELS

os.environ.update(
    LITELLM_LOCAL_MODEL_COST_MAP="True",
    LITELLM_TELEMETRY="False",
    LITELLM_MODE="PRODUCTION",
    DO_NOT_TRACK="1",
    HF_HUB_OFFLINE="1",
    LITELLM_LOG="ERROR",
    LITELLM_DISABLE_LOGGING="True",
    LITELLM_DISABLE_FALLBACKS="True",
)
import litellm
from openai import AsyncOpenAI

litellm.telemetry = False
litellm.num_retries = 0
litellm.fallbacks = []
litellm.suppress_debug_info = True
litellm.turn_off_message_logging = True
litellm.set_verbose = False
for name in (
    "LiteLLM",
    "LiteLLM Proxy",
    "LiteLLM Router",
    "openai",
    "httpx",
    "httpcore",
):
    logging.getLogger(name).setLevel(100)


active: ContextVar[dict | None] = ContextVar("active_post", default=None)


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate field")
    return data


class Wire(httpx.AsyncBaseTransport):
    """Only the pinned generation URL and explicit headers may leave this process."""

    def __init__(self, transport, mode, key, limit):
        self.url = httpx.URL(BASES[mode] + "/chat/completions")
        self.mode, self.key, self.limit, self.sent = mode, key, limit, 0
        self.inner = transport or httpx.AsyncHTTPTransport(
            retries=0, trust_env=False, verify=True
        )

    async def handle_async_request(self, request):
        call = active.get()
        if (
            call is None
            or call["sent"]
            or request.method != "POST"
            or request.url != self.url
            or request.headers.get("authorization") != "Bearer " + self.key
        ):
            raise httpx.ConnectError("destination blocked")
        call["sent"] = True
        payload = json.loads(request.content)
        expected = call["payload"]
        if payload["model"] != MODELS[self.mode] or payload.get(
            "response_format"
        ) != expected.get("response_format"):
            raise httpx.ConnectError("protocol mismatch")
        for m in payload["messages"]:
            m.setdefault("content", None)
        if payload["messages"] != expected["messages"]:
            raise httpx.ConnectError("messages changed")
        # Keep vendor differences at the last boundary, after LiteLLM normalization.
        payload.pop("max_tokens", None)
        payload.pop("max_completion_tokens", None)
        if "max_tokens" in expected:
            param = "max_tokens" if self.mode == "gemini" else "max_completion_tokens"
            payload[param] = expected["max_tokens"]
        if self.mode == "openai":
            payload["reasoning_effort"] = "none"
        if self.limit is not None and self.sent >= self.limit:
            call["error"] = Fault(429, "session_budget")
            raise httpx.ConnectError("session budget")
        wire = httpx.Request(
            "POST",
            self.url,
            json=payload,
            extensions=request.extensions,
            headers={
                "authorization": "Bearer " + self.key,
                "accept": request.headers.get("accept", "application/json"),
            },
        )
        self.sent += 1
        try:
            response = await self.inner.handle_async_request(wire)
        except httpx.TimeoutException:
            call["error"] = Fault(504, "timeout")
            raise
        if response.status_code != 200:
            call["error"] = mapped(response)
        elif not expected.get("stream"):
            try:
                await response.aread()
                raw = json.loads(response.content, object_pairs_hook=unique)
                (choice,) = raw["choices"]
                msg = choice["message"]
                if (
                    raw.get("model") != MODELS[self.mode]
                    or msg.get("role") != "assistant"
                    or (
                        choice.get("finish_reason") == "stop"
                        and not (msg.get("content") or "").strip()
                    )
                    or msg.get("refusal") is not None
                    or msg.get("function_call") is not None
                    or (
                        bool(msg.get("tool_calls"))
                        != (choice.get("finish_reason") == "tool_calls")
                    )
                    or (msg.get("tool_calls") and not expected.get("tools"))
                    or choice.get("finish_reason")
                    not in ("stop", "length", "tool_calls")
                    or raw.get("promptFeedback", {}).get("blockReason")
                    or raw.get("prompt_feedback", {}).get("block_reason")
                    or choice.get("content_filter_results", {}).get("blocked")
                    or any(
                        item.get("blocked") for item in choice.get("safetyRatings", [])
                    )
                    or (
                        not msg.get("tool_calls")
                        and not isinstance(msg.get("content"), str)
                        and choice["finish_reason"] != "length"
                    )
                ):
                    raise ValueError()
                call["raw"] = raw
            except (ValueError, KeyError, TypeError, AttributeError):
                call["error"] = Fault(502, "provider_protocol")
        return response

    async def aclose(self):
        await self.inner.aclose()


class Checked(httpx.AsyncByteStream):
    def __init__(self, source):
        self.source = source

    async def __aiter__(self):
        tail = b""
        async for part in self.source:
            tail = (tail + part)[-128:]
            yield part
        if not tail.rstrip().endswith(b"[DONE]"):
            raise httpx.ReadError("truncated")

    async def aclose(self):
        await self.source.aclose()


async def check(response):
    if response.headers.get("content-type", "").startswith("text/event-stream"):
        response.stream = Checked(response.stream)


def mapped(exc):
    status = getattr(exc, "status_code", None)
    if status == 429:
        value = getattr(getattr(exc, "response", exc), "headers", {}).get(
            "retry-after", "0"
        )
        try:
            delay = float(value)
        except ValueError:
            try:
                delay = parsedate_to_datetime(value).timestamp() - time.time()
            except (ValueError, OverflowError, TypeError, OSError):
                delay = 0
        return Fault(429, "throttled", delay if 0 < delay <= 3600 else 0)
    if isinstance(exc, litellm.Timeout) or status == 408:
        return Fault(504, "timeout")
    if isinstance(exc, litellm.APIConnectionError):
        return Fault(502, "connection")
    if status in (500, 502, 503, 504):
        return Fault(502, "transient")
    if status in (400, 413, 422):
        return Fault(400, "provider_input")
    return Fault(502, "provider_auth" if status in (401, 403) else "upstream")


class Iterator:
    def __init__(self, source):
        self.source = source

    def __aiter__(self):
        return self

    async def __anext__(self):
        return (await anext(self.source)).model_dump(exclude_none=True)

    async def aclose(self):
        await self.source.aclose()


class Adapter:
    def __init__(self, mode, secrets, transport=None, limit=None):
        self.mode, self.secrets = mode, secrets
        self.wire = Wire(
            transport, mode, secrets.get(mode.upper() + "_API_KEY", ""), limit
        )
        self.http = httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            transport=self.wire,
            event_hooks={"response": [check]},
        )
        self.client: AsyncOpenAI | None = None

    async def close(self):
        await self.http.aclose()

    async def probe(self, reg):
        return {
            t.id
            for t in reg.targets
            if t.active and t.credential in self.secrets and t.provider == self.mode
        }

    async def call(self, t, payload, timeout):
        url = BASES[self.mode]
        key = self.secrets[t.credential]
        if self.client is None:
            self.client = AsyncOpenAI(
                api_key=key, base_url=url, max_retries=0, http_client=self.http
            )
        state: dict = {"sent": False, "payload": payload}
        token = active.set(state)
        try:
            result = await litellm.acompletion(
                model="openai/" + t.model,
                api_base=url,
                api_key=key,
                client=self.client,
                num_retries=0,
                max_retries=0,
                timeout=timeout,
                caching=False,
                **payload,
            )
            if "error" in state:
                raise state["error"]
            if payload.get("stream"):
                return result
            # Keep original finish reason and absent usage, never estimated SDK tokens.
            raw = state["raw"]
            out = result.model_dump(exclude_none=True)
            out["choices"][0]["finish_reason"] = raw["choices"][0]["finish_reason"]
            usage = raw.get("usage")
            if usage:
                for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    if k in usage and (type(usage[k]) is not int or usage[k] < 0):
                        raise Fault(502, "provider_protocol")
            out["usage"] = usage
            return out
        except Fault:
            raise
        except Exception as exc:
            raise state.get("error") or mapped(exc) from None
        finally:
            active.reset(token)

    async def complete(self, target, payload, timeout):
        return await self.call(target, payload, timeout)

    async def open_stream(self, target, payload, timeout):
        return Iterator(await self.call(target, payload, timeout))
