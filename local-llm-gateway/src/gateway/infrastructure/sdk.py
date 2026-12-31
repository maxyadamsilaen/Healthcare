import json
import logging
import os
import time
from email.utils import parsedate_to_datetime

import httpx

from gateway.domain.contracts import Fault

os.environ.update(
    LITELLM_LOCAL_MODEL_COST_MAP="True",
    LITELLM_TELEMETRY="False",
    DO_NOT_TRACK="1",
    HF_HUB_OFFLINE="1",
    LITELLM_LOG="ERROR",
)
import litellm
from openai import AsyncOpenAI

litellm.telemetry = False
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


class Wire(httpx.AsyncBaseTransport):
    """Restore explicit null content stripped by the SDK on assistant tool turns."""

    def __init__(self, transport, urls):
        self.allowed = {httpx.URL(base).copy_with(path="/") for base in urls.values()}
        self.inner = transport or httpx.AsyncHTTPTransport(retries=0, trust_env=False)

    async def handle_async_request(self, request):
        if request.url.copy_with(path="/", query=None) not in self.allowed:
            raise httpx.ConnectError("destination blocked")
        if request.url.path.endswith("/chat/completions"):
            payload = json.loads(request.content)
            if any(m.get("tool_calls") for m in payload["messages"]):
                for m in payload["messages"]:
                    m.setdefault("content", None)
                headers = request.headers.copy()
                del headers["content-length"]
                request = httpx.Request(
                    "POST",
                    request.url,
                    headers=headers,
                    json=payload,
                    extensions=request.extensions,
                )
        return await self.inner.handle_async_request(request)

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
        value = getattr(getattr(exc, "response", None), "headers", {}).get(
            "retry-after", "0"
        )
        try:
            delay = float(value)
        except ValueError:
            try:
                delay = parsedate_to_datetime(value).timestamp() - time.time()
            except ValueError:
                delay = 0
        return Fault(429, "throttled", max(0, delay))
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
    def __init__(self, urls, secrets, transport=None):
        self.urls, self.secrets = urls, secrets
        self.http = httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            transport=Wire(transport, urls),
            event_hooks={"response": [check]},
        )
        self.clients: dict[str, AsyncOpenAI] = {}

    async def close(self):
        await self.http.aclose()

    async def probe(self, reg):
        ready = set()
        for t in reg.targets:
            if not t.active:
                continue
            url = self.urls[t.endpoint]
            try:
                if t.provider == "mock":
                    res = await self.http.get(url + "/models", timeout=1.5)
                    if not res.is_success or not any(
                        m.get("id") == t.model for m in res.json()["data"]
                    ):
                        continue
                if t.provider == "ollama":
                    res = await self.http.post(
                        url[:-3] + "/api/show", json={"model": t.model}, timeout=1.5
                    )
                    if not res.is_success:
                        continue
                    info = res.json()
                    required = {"completion"} | (
                        {"tools"} if "tools" in t.caps else set()
                    )
                    if (
                        info.get("remote_host")
                        or info.get("remote_model")
                        or not required.issubset(info["capabilities"])
                    ):
                        continue
            except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
                continue
            ready.add(t.id)
        return ready

    async def call(self, t, payload, timeout):
        url = self.urls[t.endpoint]
        key = self.secrets[t.credential]
        if t.id not in self.clients:
            self.clients[t.id] = AsyncOpenAI(
                api_key=key, base_url=url, max_retries=0, http_client=self.http
            )
        try:
            return await litellm.acompletion(
                model="openai/" + t.model,
                api_base=url,
                api_key=key,
                client=self.clients[t.id],
                num_retries=0,
                max_retries=0,
                timeout=timeout,
                caching=False,
                **payload,
            )
        except Exception as exc:
            raise mapped(exc) from None

    async def complete(self, target, payload, timeout):
        return (await self.call(target, payload, timeout)).model_dump(exclude_none=True)

    async def open_stream(self, target, payload, timeout):
        return Iterator(await self.call(target, payload, timeout))
