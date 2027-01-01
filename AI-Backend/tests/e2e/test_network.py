import asyncio
import os
import socket
import subprocess
import sys
from contextlib import asynccontextmanager

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from scripts.results import runtime
from tests.support import AUTH, NOTES, RESULTS, envelope, post
from tests.support import health as metadata


@asynccontextmanager
async def serve(app):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(
            uvicorn.Config(app, log_config=None, access_log=False, ws="none")
        )
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                await asyncio.sleep(0)
            yield "http://127.0.0.1:" + str(sock.getsockname()[1])
        finally:
            server.should_exit = True
            await task


async def test_retry_only_third():
    stub = FastAPI()
    calls = []

    @stub.get("/health")
    async def health():
        return metadata()

    @stub.get("/health/readiness")
    async def ready():
        return metadata() | {"ready": True}

    @stub.get("/v1/models")
    async def models():
        return {"data": [{"id": "chat-fast"}]}

    @stub.post("/v1/chat/completions")
    async def complete(req: Request):
        calls.append((await req.json())["messages"][1]["content"])
        if len(calls) == 3:
            return JSONResponse({}, 503)
        return envelope(
            RESULTS[[n["text"] for n in NOTES].index(calls[-1])],
            trace=(await req.json())["gateway_options"]["client_trace_id"],
        )

    async with serve(stub) as url:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    "from pytest_socket import socket_allow_hosts; socket_allow_hosts(['127.0.0.1','::1'],allow_unix_socket=True); import uvicorn; uvicorn.run('tests.support:scripted_app',factory=True,fd="
                    + str(sock.fileno())
                    + ",access_log=False,log_level='error')",
                ],
                pass_fds=[sock.fileno()],
                env={
                    "PYTHONPATH": "src:.",
                    **runtime("test"),
                    "PATH": os.environ["PATH"],
                    "LLM_GATEWAY_BASE_URL": url,
                    "AI_BACKEND_API_KEY": "CALLER_SENTINEL",
                    "LLM_GATEWAY_API_KEY": "GATEWAY_SENTINEL",
                    "LLM_EXPECTED_GATEWAY_MODE": "gemini",
                },
            )
            try:
                async with httpx.AsyncClient(
                    base_url=f"http://127.0.0.1:{port}", headers=AUTH, trust_env=False
                ) as c:
                    async with asyncio.timeout(20):
                        while True:
                            try:
                                assert (
                                    await c.get("/health/readiness")
                                ).status_code == 200
                                break
                            except (httpx.ConnectError, httpx.ConnectTimeout):
                                await asyncio.sleep(0.05)
                    results = {}
                    for i in [0, 1, 2, 3, 4, 2]:
                        res = await post(c, NOTES[i])
                        if len(calls) == 3:
                            assert (
                                res.status_code == 503
                                and (await c.get("/health/readiness")).status_code
                                == 200
                            )
                        else:
                            assert i not in results and res.status_code == 200
                            results[i] = res.json()
                    assert len(calls) == 6 and [results[n] for n in range(5)] == RESULTS
            finally:
                proc.terminate()
                proc.wait(timeout=10)


def test_bootstrap_idempotent(tmp_path):
    from pathlib import Path

    command = [sys.executable, str(Path("scripts/local.py").resolve()), "bootstrap"]
    keyfile = tmp_path / ".env"
    first = subprocess.run(command, cwd=tmp_path, check=True, capture_output=True)
    assert keyfile.stat().st_mode & 0o777 == 0o600
    value = keyfile.read_bytes()
    assert value.startswith(b"AI_BACKEND_API_KEY=")
    second = subprocess.run(command, cwd=tmp_path, check=True, capture_output=True)
    assert keyfile.read_bytes() == value
    assert not first.stdout + first.stderr + second.stdout + second.stderr
