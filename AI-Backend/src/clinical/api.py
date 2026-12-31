import asyncio
import hmac
import logging
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer
from starlette.requests import ClientDisconnect

from .config import Settings
from .extraction import Extractor
from .gateway import Gateway
from .models import ClinicalNoteIn, ClinicalNoteResult
from .protocol import Correlation, Failure, decode

PATH = "/v1/tools/metadata_extraction"


def error(failure, ids):
    headers = {"Retry-After": failure.retry} if failure.retry else {}
    return JSONResponse(
        dict(
            error=dict(
                code=failure.code,
                message=failure.code.replace("_", " "),
                request_id=ids.request,
            )
        ),
        failure.status,
        headers,
    )


async def read_input(request, cfg):
    key = cfg.ai_backend_api_key.get_secret_value()
    if not key or not hmac.compare_digest(
        request.headers.get("authorization", "").encode(), ("Bearer " + key).encode()
    ):
        raise Failure(401, "unauthorized")
    if (
        request.headers.get("content-type", "").partition(";")[0].lower().strip()
        != "application/json"
    ):
        raise Failure(415, "unsupported_media_type")
    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > 262144:
            raise Failure(413, "payload_too_large")
        buf.extend(chunk)
    try:
        decode(bytes(buf))
    except (ValueError, RecursionError):
        raise Failure(400, "invalid_json") from None
    return bytes(buf)


class Guard:
    def __init__(self, app, cfg, clock):
        self.app, self.cfg, self.clock = app, cfg, clock

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope, receive)
        ids = request.state.ids = Correlation.fresh()
        request.state.end = self.clock() + self.cfg.request_deadline_seconds
        extraction = scope["path"] == PATH and request.method == "POST"
        started = False

        async def respond(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = message["headers"]
                headers.extend(
                    [
                        (b"cache-control", b"no-store"),
                        (b"x-request-id", ids.request.encode()),
                        (b"x-trace-id", ids.trace.encode()),
                    ]
                )
                if ids.gateway:
                    headers.append((b"x-gateway-request-id", ids.gateway.encode()))
                if extraction and message["status"] == 200:
                    headers.append(
                        (
                            b"x-simulated",
                            str(self.cfg.llm_expected_gateway_mode == "offline")
                            .lower()
                            .encode(),
                        )
                    )
            await send(message)

        try:
            if not extraction:
                return await self.app(scope, receive, respond)
            async with asyncio.timeout(self.cfg.request_deadline_seconds):
                body = await read_input(request, self.cfg)
                sent = False

                async def replay():
                    nonlocal sent
                    if sent:
                        return await receive()
                    sent = True
                    return dict(type="http.request", body=body, more_body=False)

                await self.app(scope, replay, respond)
                return
        except ClientDisconnect:
            return
        except TimeoutError:
            failure = Failure(504, "gateway_timeout")
        except Failure as exc:
            failure = exc
        if not started:
            await error(failure, ids)(scope, receive, respond)


async def connected(request, job):
    task = asyncio.create_task(job)
    waiter = asyncio.create_task(request.receive())
    try:
        await asyncio.wait((task, waiter), return_when=asyncio.FIRST_COMPLETED)
        if not task.done():
            raise ClientDisconnect()
        return task.result()
    finally:
        task.cancel()
        waiter.cancel()
        await asyncio.gather(task, waiter, return_exceptions=True)


def create(settings=None, transport=None, clock=time.monotonic, *, test_slots=None):
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        for name in ("httpx", "httpcore"):
            logging.getLogger(name).setLevel(logging.WARNING)
        async with httpx.AsyncClient(
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            timeout=cfg.llm_http_timeout_seconds,
        ) as client:
            app.state.gateway = Gateway(cfg, client)
            app.state.extractor = Extractor(
                app.state.gateway, clock, test_slots or cfg.max_concurrent_extractions
            )
            yield

    app = FastAPI(title="AI-Backend", lifespan=lifespan, redirect_slashes=False)
    app.add_middleware(Guard, cfg=cfg, clock=clock)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return error(Failure(422, "invalid_note"), request.state.ids)

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/health/readiness")
    async def readiness():
        try:
            await app.state.gateway.check()
        except (TimeoutError, Failure):
            return JSONResponse(dict(ready=False, local_only=cfg.local), 503)
        return dict(ready=True, local_only=True)

    @app.post(
        PATH,
        response_model=ClinicalNoteResult,
        dependencies=[Depends(HTTPBearer(auto_error=False))],
    )
    async def extract(note: ClinicalNoteIn, request: Request):
        return await connected(
            request,
            app.state.extractor.extract(note, request.state.ids, request.state.end),
        )

    return app
