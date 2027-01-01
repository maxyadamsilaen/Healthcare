import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime
from uuid import UUID, uuid4

import asyncpg
import httpx
from fastapi import APIRouter, Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPBearer

from gateway.domain.contracts import Fault, Name
from gateway.domain.contracts import Request as Body
from gateway.domain.policy import authenticate
from gateway.infrastructure.audit import Audit, Repository
from gateway.infrastructure.sdk import Adapter
from gateway.infrastructure.settings import Settings
from gateway.usecase.engine import Engine, Run


async def ready(app, force=True):
    s = app.state
    observed = s.generation
    async with s.probe_lock:
        if observed == s.generation and (force or time.monotonic() >= s.expires):
            try:
                async with asyncio.timeout(6):
                    await s.pool.fetchval(
                        "SELECT provider FROM llm_gateway.llm_usage_logs LIMIT 1"
                    )
                    verified = await s.adapter.probe(s.reg)
            except (
                TimeoutError,
                httpx.HTTPError,
                asyncpg.PostgresError,
                asyncpg.InterfaceError,
                OSError,
                ValueError,
            ):
                verified = set()
            s.engine.ready = verified
            s.generation += 1
            s.expires = time.monotonic() + 5
        return bool(s.engine.ready)


async def until_disconnect(request, run):
    task = asyncio.create_task(run.execute())

    async def watch():
        while (await request.receive())["type"] != "http.disconnect":
            pass

    watcher = asyncio.create_task(watch())
    try:
        await asyncio.wait([task, watcher], return_when=asyncio.FIRST_COMPLETED)
        if task.done():
            return task.result()
        raise Fault(499, "cancelled")
    finally:
        watcher.cancel()
        task.cancel()
        await asyncio.gather(task, watcher, return_exceptions=True)


class Guard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope, receive)
        rid = request.state.rid = str(uuid4())

        async def respond(message):
            if message["type"] == "http.response.start":
                message["headers"].append((b"x-request-id", rid.encode()))
            await send(message)

        try:
            if request.url.path.startswith("/v1/"):
                request.state.client = authenticate(
                    request.app.state.keys, request.headers.get("authorization", "")
                )
                if request.method == "POST":
                    buffer = bytearray()
                    async for part in request.stream():
                        if len(buffer) + len(part) > 262144:
                            raise Fault(422, "body_limit")
                        buffer.extend(part)
                    data: bytearray | None = buffer

                    async def replay():
                        nonlocal data
                        if data is None:
                            return await receive()
                        body, data = bytes(data), None
                        return dict(type="http.request", body=body)

                    return await self.app(scope, replay, respond)
            return await self.app(scope, receive, respond)
        except Fault as err:
            await JSONResponse(
                err.body(rid),
                err.status,
                headers={"Retry-After": str(int(err.delay) or 1)} if err.delay else {},
            )(scope, receive, respond)


class SSE(StreamingResponse):
    def __init__(self, run, first):
        self.run = run

        async def events():
            async for item in run.chunks(first):
                yield "data: " + json.dumps(item, ensure_ascii=False) + "\n\n"
            if run.row["status"] == "success":
                yield "data: [DONE]\n\n"

        super().__init__(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache"},
        )

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self.run.close()


def create(
    settings=None, dsn=None, transport=None, repository=Repository, *, limit=None
):
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        s = app.state
        s.reg, s.keys, secrets = cfg.load()
        s.pool = await asyncpg.create_pool(
            dsn or os.environ["DATABASE_URL"], min_size=1, max_size=5
        )
        s.adapter = Adapter(cfg.mode, secrets, transport, limit)
        s.repo = repository(s.pool)
        s.audit = Audit(s.repo)
        s.engine = Engine(
            s.reg,
            cfg.mode,
            s.adapter,
            s.audit,
            time.monotonic,
        )
        s.engine.simulated = transport is not None
        s.probe_lock = asyncio.Lock()
        s.generation = 0
        s.expires = 0
        s.engine.refresh = lambda: ready(app, False)
        await ready(app)
        try:
            yield
        finally:
            await s.audit.close()
            await s.adapter.close()
            await s.pool.close()

    app = FastAPI(title="Local LLM Gateway", version="1.0.0", lifespan=lifespan)
    app.add_middleware(Guard)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse(Fault(422, "invalid_request").body(request.state.rid), 422)

    def status():
        engine = app.state.engine
        return dict(
            mode=cfg.mode,
            provider=cfg.mode,
            model=cfg.model,
            processing="cloud",
            simulated=engine.simulated,
            access="simulated"
            if engine.simulated
            else "observed_success"
            if engine.successful
            else "untested",
            configuration=cfg.problem or "configured",
        )

    @app.get("/health")
    async def health():
        return dict(status="ok", version=app.version, **status())

    @app.get("/health/readiness")
    async def readiness():
        ok = await ready(app)
        return JSONResponse(dict(ready=ok, **status()), 200 if ok else 503)

    private = APIRouter(
        prefix="/v1", dependencies=[Depends(HTTPBearer(auto_error=False))]
    )

    @private.get("/metrics")
    async def metrics(request: Request):
        s = app.state
        return dict(
            audit_lost=s.audit.lost,
            audit_queued=s.audit.queue.qsize(),
            audit_writing=s.audit.inflight,
            connections=s.pool.get_size(),
            idle=s.pool.get_idle_size(),
        )

    @private.get("/models")
    async def models(request: Request):
        await ready(app, False)
        reg = app.state.reg
        return dict(
            object="list",
            data=[
                dict(id=name, object="model", created=0, owned_by="gateway")
                for name in request.state.client.aliases
                if any(
                    t.active
                    and t.id in app.state.engine.ready
                    and t.id in reg.aliases[name]
                    for t in reg.targets
                )
            ],
        )

    @private.post("/chat/completions")
    async def chat(body: Body, request: Request):
        run = Run(app.state.engine, request.state.client, body, request.state.rid)
        result = await until_disconnect(request, run)
        return SSE(run, result) if body.stream else result

    @private.get("/usage")
    async def usage(
        request: Request,
        trace: Name | None = None,
        alias: Name | None = None,
        status: Name | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = Query(25, ge=1, le=100),
        offset: int = Query(0, ge=0),
    ):
        return await app.state.repo.usage(
            request.state.client, trace, alias, status, start, end, limit, offset
        )

    @private.get("/requests/{request_id}")
    async def detail(request: Request, request_id: UUID):
        return await app.state.repo.detail(request.state.client, request_id)

    app.include_router(private)
    return app


logging.basicConfig(level=logging.INFO, format="%(message)s")
