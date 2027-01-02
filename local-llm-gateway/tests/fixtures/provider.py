import asyncio
import json
import time
from collections import deque

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from gateway.domain.contracts import Request as Body
from tests.fixtures.sample import example


def fixture(record=False):
    app = FastAPI()
    s = app.state
    s.calls = []
    s.completions = {}
    s.actions = deque()
    s.barrier = None
    s.release = asyncio.Event()
    s.closed = asyncio.Event()
    s.usage = dict(prompt_tokens=10000, completion_tokens=2000, total_tokens=12000)

    @app.post("/v1/chat/completions")
    async def chat(request: Request, body: Body):
        if record:
            s.calls.append((dict(request.headers), await request.json()))
        if s.barrier:
            await s.barrier.wait()
        action = s.actions.popleft() if s.actions else "ok"
        if isinstance(action, int):
            return JSONResponse(
                {"error": {"message": "SENTINEL", "type": "upstream"}},
                action,
                headers={"Retry-After": "3"},
            )
        if action == "wait":
            await s.release.wait()
        base = dict(id="chatcmpl-123", created=int(time.time()), model=body.model)
        text = "Contoh 🌏 " + body.model
        if body.response_format:
            template = body.response_format.json_schema
            try:
                text = (
                    example(template.definition)
                    if template
                    else json.dumps({"value": "demo"})
                )
                if template and template.name in s.completions:
                    text = json.dumps(s.completions[template.name])
            except (ValueError, KeyError, IndexError, TypeError, RecursionError):
                return JSONResponse({"error": {"message": "unsupported schema"}}, 400)
        if action == "truncate":
            text = text[:1]
        tool = body.tools and body.tool_choice != "none"
        call = (
            dict(
                id="call_1",
                type="function",
                function=dict(name=body.tools[0].function.name, arguments='{"x":"ok"}'),
            )
            if tool
            else {}
        )
        finish = "tool_calls" if tool else "stop"
        if not body.stream:
            msg = {"tool_calls": [call], "content": None} if tool else {"content": text}
            return base | dict(
                object="chat.completion",
                choices=[
                    dict(
                        index=0,
                        message=dict(role="assistant", **msg),
                        finish_reason=finish,
                    )
                ],
                usage=s.usage,
            )

        async def events():
            def emit(delta, reason=None, usage=None):
                chunk = base | dict(
                    object="chat.completion.chunk",
                    choices=[]
                    if usage
                    else [dict(index=0, delta=delta, finish_reason=reason)],
                )
                if usage:
                    chunk["usage"] = usage
                return "data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n"

            try:
                if action == "empty":
                    return
                if action == "first":
                    yield 'data: {"error":{"message":"SENTINEL"}}\n\n'
                    return
                parts = [{"content": text[:8]}, {"content": text[8:]}]
                if tool:
                    parts = [
                        dict(
                            tool_calls=[
                                call
                                | dict(
                                    index=0,
                                    function=call["function"] | dict(arguments='{"x":'),
                                )
                            ]
                        ),
                        dict(
                            tool_calls=[dict(index=0, function=dict(arguments='"ok"}'))]
                        ),
                    ]
                yield emit(dict(role="assistant", **parts[0]))
                if action == "pause":
                    await s.release.wait()
                if action == "broken":
                    return
                if action == "error":
                    yield 'data: {"error":{"message":"SENTINEL"}}\n\n'
                    return
                yield emit(parts[1])
                yield emit({}, finish)
                if body.stream_options and body.stream_options.include_usage:
                    yield emit({}, usage=s.usage)
                yield "data: [DONE]\n\n"
            finally:
                s.closed.set()

        return StreamingResponse(events(), media_type="text/event-stream")

    return app


class Relay(httpx.AsyncHTTPTransport):
    """Test transport for a real loopback streaming fixture."""

    def __init__(self, base):
        super().__init__(retries=0, trust_env=False)
        self.url = httpx.URL(base + "/chat/completions")
        assert self.url.host == "127.0.0.1"

    async def handle_async_request(self, request):
        request.url = self.url
        request.headers["host"] = self.url.netloc.decode()
        return await super().handle_async_request(request)
