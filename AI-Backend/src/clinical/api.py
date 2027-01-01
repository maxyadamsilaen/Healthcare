import asyncio
import hmac
import logging
import time
from contextlib import asynccontextmanager
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer
from starlette.requests import ClientDisconnect

from .config import Settings
from .demo import permitted
from .extraction import Extractor
from .gateway import Gateway
from .models import ClinicalNoteIn, ClinicalNoteResult
from .protocol import Correlation, Failure, decode
from .repository import Repository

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
    keys = request.headers.getlist("idempotency-key")
    if keys:
        try:
            (key,) = keys
            operation = UUID(key)
            if operation.version != 4 or str(operation) != key.lower():
                raise ValueError()
            request.state.ids.operation = operation
        except ValueError:
            raise Failure(400, "invalid_idempotency_key") from None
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
        start = self.clock()
        request.state.end = start + self.cfg.request_deadline_seconds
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
                if extraction:
                    ids.timing["total"] = self.clock() - start
                    ids.timing["remaining"] = max(
                        0, self.cfg.request_deadline_seconds - ids.timing["total"]
                    )
                    if ids.state != "NEW":
                        headers.extend(
                            [
                                (b"x-operation-attempts-used", str(ids.used).encode()),
                                (b"x-operation-status", ids.state.encode()),
                            ]
                        )
                    headers.append(
                        (b"x-action-sources", ",".join(ids.sources).encode())
                    )
                    headers.extend(
                        [
                            (b"x-operation-id", str(ids.operation).encode()),
                            (b"x-extraction-attempts", str(ids.attempts).encode()),
                            (b"x-agent-model-calls", str(ids.calls).encode()),
                            (b"x-save-calls", str(ids.saves).encode()),
                            (b"x-action-source", ids.source.encode()),
                            (
                                b"server-timing",
                                ", ".join(
                                    f"{name};dur={seconds * 1000:.2f}"
                                    for name, seconds in ids.timing.items()
                                ).encode(),
                            ),
                        ]
                    )
                if ids.gateway:
                    headers.append((b"x-gateway-request-id", ids.gateway.encode()))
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
        except Exception:
            failure = Failure(500, "internal_error")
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


def create(
    settings=None,
    transport=None,
    clock=time.monotonic,
    *,
    test_slots=None,
    repository=None,
    router=None,
    allow=permitted,
):
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        for name in ("httpx", "httpcore"):
            logging.getLogger(name).setLevel(logging.WARNING)
        async with (
            httpx.AsyncClient(
                transport=transport,
                trust_env=False,
                follow_redirects=False,
                timeout=cfg.llm_http_timeout_seconds,
            ) as client,
            repository or Repository(cfg) as repo,
        ):
            app.state.gateway = Gateway(cfg, client)
            app.state.extractor = Extractor(
                app.state.gateway,
                clock,
                repo,
                test_slots or cfg.max_concurrent_extractions,
                router,
                allow,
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
            await app.state.extractor.repo.find()
            await app.state.gateway.check()
        except (TimeoutError, Failure):
            return JSONResponse(
                dict(
                    ready=False,
                    local_only=False,
                    processing="cloud",
                    provider=cfg.llm_expected_gateway_mode if cfg.local else None,
                ),
                503,
            )
        return dict(
            ready=True,
            local_only=False,
            processing="cloud",
            provider=cfg.llm_expected_gateway_mode,
            model=cfg.vendor_model,
            simulated=cfg.simulated,
            access="not_probed",
        )

    @app.post(
        PATH,
        response_model=ClinicalNoteResult,
        description="One German note. Automatically persist the first technically valid result. Cloud processing restricted to reviewed synthetic samples.",
        openapi_extra={
            "parameters": [
                {
                    "name": "Idempotency-Key",
                    "in": "header",
                    "required": False,
                    "schema": {"type": "string", "format": "uuid"},
                    "description": "Random UUID v4 per operation, reuse after response loss.",
                }
            ]
        },
        responses={
            200: {
                "headers": {
                    name: {"schema": schema}
                    for name, schema in {
                        **{
                            name: {"type": "string", "format": "uuid"}
                            for name in (
                                "X-Operation-ID",
                                "X-Result-ID",
                                "X-Request-ID",
                                "X-Trace-ID",
                                "X-Gateway-Request-ID",
                            )
                        },
                        **{
                            name: {"type": "integer"}
                            for name in (
                                "X-Extraction-Attempts",
                                "X-Operation-Attempts-Used",
                                "X-Agent-Model-Calls",
                                "X-Saved-Attempts",
                                "X-Save-Calls",
                            )
                        },
                        "X-Save-Status": {
                            "type": "string",
                            "enum": ["saved", "already_saved"],
                        },
                        "X-Provider": {"type": "string"},
                        "X-Provider-Model": {"type": "string"},
                        "X-Simulated": {"type": "boolean"},
                        "Server-Timing": {"type": "string"},
                        "X-Action-Sources": {"type": "string"},
                        "X-Operation-Status": {"type": "string"},
                        "X-Action-Source": {"type": "string"},
                        "X-All-Empty": {"type": "boolean"},
                    }.items()
                }
            },
            403: {"description": "Only reviewed synthetic samples permitted"},
            409: {"description": "Operation conflict"},
            429: {
                "description": "Operation active or capacity exceeded. Respect Retry-After."
            },
            502: {"description": "Protocol failure or exhausted attempts"},
            503: {"description": "Store or gateway unavailable"},
            504: {"description": "Deadline exceeded"},
        },
        dependencies=[Depends(HTTPBearer(auto_error=False))],
    )
    async def extract(note: ClinicalNoteIn, request: Request):
        ids = request.state.ids
        stored = await connected(
            request,
            app.state.extractor.extract(note, request.state.ids, request.state.end),
        )

        ids.gateway = str(stored.gateway)
        result = stored.result().model_dump()
        return JSONResponse(
            result,
            headers={
                "X-Save-Status": stored.status,
                "X-Provider": stored.provider,
                "X-Provider-Model": stored.model,
                "X-Simulated": str(stored.simulated).lower(),
                "X-Result-ID": str(stored.result_id),
                "X-Saved-Attempts": str(stored.attempts),
                "X-All-Empty": str(not any(result.values())).lower(),
            },
        )

    return app
