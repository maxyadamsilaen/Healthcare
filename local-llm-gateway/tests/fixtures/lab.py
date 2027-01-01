"""Ephemeral loopback servers. Test controls use the parent process pipe only."""

import asyncio
import json
import os
import random
import sys
import time
from contextlib import AsyncExitStack

from pytest_socket import socket_allow_hosts


async def main():
    socket_allow_hosts(["127.0.0.1", "::1"], allow_unix_socket=True)
    from gateway.domain.contracts import Fault, Request, estimate_input, token_budget
    from gateway.domain.policy import plan
    from gateway.infrastructure.settings import Settings
    from gateway.interface.api import create
    from tests.conftest import serve
    from tests.fixtures.diagnostic import current, observe, probe
    from tests.fixtures.provider import fixture

    spans = {}
    mode = sys.argv[1]
    assert mode in ("offline", "ollama")
    cfg = Settings(mode=mode, profile="fast" if mode == "ollama" else "default")
    reg, keys, secrets = Settings(mode="ollama", profile="fast").load()
    principal = keys[os.environ["CLIENT_A_KEY"]]
    counts = {"gateway": 0, "provider": 0}

    def counted(app, name):
        async def handle(scope, receive, send):
            if (
                scope.get("method") == "POST"
                and scope["path"] == "/v1/chat/completions"
            ):
                counts[name] += 1
                if name == "gateway":
                    sample = {"start": time.monotonic()}
                    token = current.set(sample)
                    try:
                        return await app(scope, receive, send)
                    finally:
                        current.reset(token)
                        sample.pop("start", None)
                        rid = scope["state"]["rid"]
                        spans.setdefault(rid, {}).update(sample)
            await app(scope, receive, send)

        return handle

    async with AsyncExitStack() as stack:
        urls = cfg.urls()
        if mode == "offline":
            provider = fixture()
            urls["fixture"] = await stack.enter_async_context(
                serve(counted(provider, "provider"))
            )
        app = create(cfg, os.environ["TEST_DSN"], urls)
        url = await stack.enter_async_context(serve(counted(app, "gateway")))
        observe(app.state, spans)
        print(json.dumps({"url": url}), flush=True)
        while line := await asyncio.to_thread(sys.stdin.readline):
            if line.startswith("probe "):
                result = await probe(app.state, json.loads(line[6:]))
            elif line.strip() == "timings":
                await asyncio.wait_for(app.state.audit.flush(), 10)
                result = dict(spans)
            elif mode == "offline" and line.strip() == "truncate-twice":
                provider.state.actions.extend(["truncate", "truncate"])
                result = {"queued": 2}
            elif line.strip() == "stats":
                await asyncio.wait_for(app.state.audit.flush(), 10)
                result = {**counts, "lost": app.state.audit.lost}
            else:
                req = Request.model_validate_json(line)
                material = req.input_material()
                target = reg.targets[0]
                try:
                    first = next(
                        plan(
                            reg,
                            principal,
                            req,
                            random.Random(1),
                            {"small"},
                            secrets,
                            {},
                        )
                    )[0]
                    route = first.id
                except Fault as exc:
                    route = exc.code
                result = dict(
                    bytes=len(line.rstrip().encode()),
                    estimated=estimate_input(target, req, material),
                    budget=token_budget(target, req, material),
                    route=route,
                )
            print(json.dumps(result), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
