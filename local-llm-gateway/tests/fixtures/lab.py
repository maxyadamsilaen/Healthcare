"""Private, sequential test runner. Controls use the parent process pipe only."""

import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack


async def main():
    simulated = sys.argv[1] == "test"
    if simulated:
        from pytest_socket import socket_allow_hosts

        socket_allow_hosts(["127.0.0.1", "::1"], allow_unix_socket=True)
        os.environ.update(
            LLM_PROVIDER="gemini",
            GEMINI_API_KEY="dummy-test",
            GEMINI_FREE_TIER_CONFIRMED="true",
        )
    else:
        from scripts.doctor import configure

        configure()
        if (
            sys.argv[1] not in ("gemini", "configured")
            or os.environ["LLM_PROVIDER"] != "gemini"
            or os.getenv("OPENAI_ENABLED", "false").lower() != "false"
        ):
            raise SystemExit("Blocked provider selection")
    if sys.argv[1] != "configured":
        os.environ.update(
            CLIENT_A_KEY=os.environ["LAB_KEY"],
            CLIENT_B_KEY="b-" + os.environ["LAB_KEY"],
        )
    from gateway.infrastructure.settings import Settings
    from gateway.interface.api import create
    from tests.conftest import serve

    cfg = Settings()
    cfg.load()
    if cfg.problem:
        raise SystemExit(cfg.problem)
    async with AsyncExitStack() as resources:
        relay = None
        if simulated:
            from tests.fixtures.provider import Relay, fixture

            provider = fixture()
            relay = Relay(await resources.enter_async_context(serve(provider)))
        app = create(
            cfg,
            os.environ["TEST_DSN"],
            transport=relay,
            limit=None if simulated else 10,
        )
        received = 0

        async def counted(scope, receive, send):
            nonlocal received
            if (
                scope.get("method") == "POST"
                and scope["path"] == "/v1/chat/completions"
            ):
                received += 1
            await app(scope, receive, send)

        url = await resources.enter_async_context(serve(counted))
        print(json.dumps({"url": url}), flush=True)
        while line := await asyncio.to_thread(sys.stdin.readline):
            if line.strip() == "stats":
                await asyncio.wait_for(app.state.audit.flush(), 10)
                result = dict(
                    gateway=received,
                    provider=app.state.adapter.wire.sent,
                    lost=app.state.audit.lost,
                )
            elif simulated and line.startswith("completion "):
                provider.state.completions = json.loads(line.split(" ", 1)[1])
                result = {"configured": True}
            elif simulated and line.strip() == "truncate-twice":
                provider.state.actions.extend(["ok", "truncate", "ok", "truncate"])
                result = {"queued": 2}
            else:
                raise ValueError()
            print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception:
        raise SystemExit("Gateway lab unavailable") from None
