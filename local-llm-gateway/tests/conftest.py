import asyncio
import os
import socket
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest


@pytest.fixture
def env(monkeypatch):
    for k in ["CLIENT_A_KEY", "CLIENT_B_KEY", "GEMINI_API_KEY"]:
        monkeypatch.setenv(k, "test-" + k)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_FREE_TIER_CONFIRMED", "true")
    monkeypatch.setenv("OPENAI_ENABLED", "false")
    for k in (
        "MODE",
        "PROFILE",
        "GEMINI_MODEL",
        "OPENAI_MODEL",
        "LLM_REQUIRE_LOCAL_PROCESSING",
        "ALLOW_CLOUD",
        "ISOLATED_LAB",
        "GROQ_FREE_CONFIRMED",
        "OPENAI_API_KEY",
    ):
        monkeypatch.delenv(k, raising=False)


@asynccontextmanager
async def serve(app):
    import uvicorn

    started = asyncio.Event()

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            started.set()

        @__import__("contextlib").contextmanager
        def capture_signals(self):
            yield

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = Server(
            uvicorn.Config(
                app,
                log_config=None,
                access_log=False,
                ws="none",
                timeout_graceful_shutdown=2,
            )
        )
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            await asyncio.wait_for(started.wait(), 60)
            yield "http://127.0.0.1:" + str(sock.getsockname()[1]) + "/v1"
        finally:
            server.should_exit = True
            await task


@pytest.fixture
async def lab(env):
    from contextlib import AsyncExitStack

    import httpx
    import openai

    from gateway.infrastructure.settings import Settings
    from gateway.interface.api import create
    from tests.fixtures.provider import Relay, fixture

    mock = fixture(True)
    async with serve(mock) as base, AsyncExitStack() as stack:

        async def launch(settings=None, port=None):
            app = create(settings or Settings(), os.environ["TEST_DSN"], Relay(base))
            url = await stack.enter_async_context(serve(app))
            return app, url

        app, url = await launch()

        def headers(who):
            return {"Authorization": "Bearer test-CLIENT_" + who + "_KEY"}

        async def client(who):
            return await stack.enter_async_context(
                httpx.AsyncClient(
                    base_url=url, headers=headers(who), trust_env=False, timeout=20
                )
            )

        sdk = await stack.enter_async_context(
            openai.AsyncOpenAI(
                api_key="test-CLIENT_A_KEY",
                base_url=url,
                max_retries=0,
                http_client=httpx.AsyncClient(trust_env=False),
            )
        )
        try:
            yield SimpleNamespace(
                a=await client("A"),
                b=await client("B"),
                sdk=sdk,
                m=mock.state,
                s=app.state,
                url=url,
                base=base,
                launch=launch,
            )
        finally:
            mock.state.release.set()


MIN = dict(
    model="chat-fast",
    messages=[dict(role="user", content="Tulis kata contoh dengan huruf kapital.")],
)
TOOL = dict(
    type="function",
    function=dict(
        name="never_run",
        parameters={"type": "object", "properties": {"x": {"type": "string"}}},
    ),
)
SCHEMA = dict(
    type="json_schema",
    json_schema=dict(name="result", schema=TOOL["function"]["parameters"]),
)
PATH = "/chat/completions"
