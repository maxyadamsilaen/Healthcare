"""Local lab only. Numeric spans and transport comparisons, never message logs."""

import asyncio
import json
import time
from contextvars import ContextVar

from gateway.domain.contracts import Fault, Request

current = ContextVar("sample", default=None)


def ms(start):
    return round(1000 * (time.monotonic() - start), 3)


def timer(method, key):
    async def timed(*args, **kwargs):
        sample = current.get()
        start = time.monotonic()
        try:
            return await method(*args, **kwargs)
        finally:
            if sample is not None:
                sample[key] = ms(start)

    return timed


def observe(state, spans):
    original = state.engine.slots.acquire
    queue = timer(original, "queue_ms")

    async def acquire():
        sample = current.get()
        if sample is not None:
            sample["ingress_ms"] = ms(sample.pop("start"))
        return await queue()

    state.engine.slots.acquire = acquire
    save = state.repo.save

    async def audit(row):
        start = time.monotonic()
        await save(row)
        spans.setdefault(row["request_id"], {})["audit_write_ms"] = ms(start)

    state.repo.save = audit
    complete = state.adapter.complete

    async def measured(target, payload, timeout):
        sample = current.get()
        if sample is not None:
            sample["expected"] = payload
        try:
            return await timer(complete, "adapter_ms")(target, payload, timeout)
        finally:
            if sample is not None:
                sample.pop("expected", None)

    state.adapter.complete = measured

    async def inspect(req):
        sample = current.get()
        if sample is not None and req.url.path.endswith("/chat/completions"):
            sent = json.loads(req.content)
            sample["wire_requests"] = sample.get("wire_requests", 0) + 1
            sample["wire_changes"] = [
                k
                for k in (
                    "messages",
                    "response_format",
                    "stream",
                    "max_tokens",
                    "temperature",
                    "max_completion_tokens",
                )
                if sent.get(k) != sample["expected"].get(k)
            ]
            sample["wire_stream"] = bool(sent.get("stream", False))
            sample["wire_limit"] = sent.get(
                "max_tokens", sent.get("max_completion_tokens")
            )
            sample["wire_equal"] = all(
                sent.get(k) == v for k, v in sample.get("expected", {}).items()
            )

    async def status(response):
        sample = current.get()
        if sample is not None and response.request.url.path.endswith(
            "/chat/completions"
        ):
            sample["provider_http"] = response.status_code

    state.adapter.http.event_hooks["request"].append(inspect)
    state.adapter.http.event_hooks["response"].append(status)


async def probe(state, body):
    req = Request.model_validate(body)
    opts = req.gateway_options
    target = state.reg.targets[0]
    if (
        req.model != "chat-fast"
        or not target.local
        or opts.retry != 0
        or opts.fallback_strategy != "none"
        or not opts.require_local_processing
        or req.stream
        or target.id not in state.engine.ready
    ):
        return {"error": "policy"}
    sample = {}
    token = current.set(sample)
    try:
        async with asyncio.timeout(45):
            data = await state.adapter.complete(target, req.payload(), 45)
        return {"data": data, "timing": sample}
    except (Fault, TimeoutError) as exc:
        return {"error": getattr(exc, "code", "timeout"), "timing": sample}
    finally:
        current.reset(token)
