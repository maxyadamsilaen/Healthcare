import json
import time
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx

from clinical.api import PATH, create
from clinical.config import Settings
from scripts.results import runtime

NOTES = json.loads(Path(__file__).with_name("synthetic.json").read_text())
NOTE = NOTES[-1]


def med(name, dose, status):
    return dict(name=name, dose=dose, status=status)


def result(sym=(), meds=(), warnings=(), actions=(), flags=()):
    return dict(
        symptoms=list(sym),
        medications=list(meds),
        allergies_or_warnings=list(warnings),
        follow_up_actions=list(actions),
        uncertainty_flags=list(flags),
    )


RESULTS = [
    result(
        ["Trockener Husten seit drei Tagen"],
        [med("Ibuprofen", "400mg bei Bedarf", "uncertain")],
        actions=["Viel trinken", "Wiedervorstellung bei Fieber > 38.5 C"],
        flags=["Anwendung offen", "Fieber verneint"],
    ),
    result(
        meds=[
            med("Ramipril", "5mg", "active"),
            med("Amlodipin", "5mg", "stopped"),
            med("HCT", "12.5mg", "uncertain"),
        ],
        warnings=["Knöchelödeme"],
        flags=["HCT Umstellung nur besprochen", "Amlodipin vor zwei Wochen abgesetzt"],
    ),
    result(
        actions=["Nachkontrolle am kommenden Dienstag"],
        flags=[
            "Angehöriger berichtet Sturz mit Spitalsaufenthalt letzte Woche",
            "Entlassungsbericht fehlt",
            "Keine neuen Arzneien bekannt laut Angehörigem",
        ],
    ),
    result(
        meds=[med("Fosfomycin", "3g einmalig", "prescribed")],
        warnings=["Penicillinallergie vermutet, unbestätigt"],
        actions=["Kontrolle nur bei anhaltenden Beschwerden"],
    ),
    result(
        meds=[med("Metf...", None, "uncertain")],
        actions=["Dosis und Termin bei Praxis erfragen"],
        flags=[
            "Name unvollständig",
            "Dosis und Einheit unklar",
            "14.05. ohne Jahr",
            "Pause unklar",
        ],
    ),
]
AUTH = {"Authorization": "Bearer CALLER_SENTINEL"}


def envelope(value=None, mode="offline", trace="from_request"):
    return dict(
        model="chat-fast",
        gateway_metadata=dict(
            request_id=str(uuid4()),
            mode=mode,
            simulated=mode == "offline",
            trace=trace,
            attempts=1,
            fallback=False,
            model="synthetic-small" if mode == "offline" else "gemma3:4b",
            deployment="a" if mode == "offline" else "small",
        ),
        choices=[
            dict(
                finish_reason="stop",
                message=dict(
                    role="assistant",
                    content=json.dumps(RESULTS[-1] if value is None else value),
                ),
            )
        ],
    )


class Stub:
    def __init__(self):
        self.posts = []
        self.calls = []
        self.response = None
        self.mode = "offline"
        self.ready = True
        self.alias = "chat-fast"

    async def handle(self, req):
        self.calls.append(req)
        if req.method == "GET":
            return httpx.Response(
                200,
                json={
                    "/health": dict(mode=self.mode),
                    "/health/readiness": dict(ready=self.ready),
                    "/v1/models": dict(data=[dict(id=self.alias)]),
                }[req.url.path],
            )
        self.posts.append(req)
        if callable(self.response):
            response = await self.response(req)
        elif isinstance(self.response, Exception):
            raise self.response
        else:
            response = (
                self.response
                if self.response is not None
                else httpx.Response(200, json=envelope(mode=self.mode))
            )
        if response.status_code == 200 and b"from_request" in response.content:
            trace = json.loads(req.content)["gateway_options"]["client_trace_id"]
            return httpx.Response(
                200,
                content=response.content.replace(b"from_request", trace.encode()),
                headers=response.headers,
            )
        return response


@asynccontextmanager
async def harness(
    stub=None, slots=1, router=None, repository=None, clock=time.monotonic, **options
):
    cfg = Settings(
        _env_file=None,
        **(
            dict(
                ai_backend_api_key="CALLER_SENTINEL",
                **{k.lower(): v for k, v in runtime("offline").items()},
                llm_gateway_api_key="GATEWAY_SENTINEL",
            )
            | options
        ),
    )
    app = create(
        cfg,
        httpx.MockTransport(stub.handle) if stub else None,
        clock=clock,
        test_slots=slots,
        router=router,
        repository=repository,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            base_url="http://127.0.0.1",
            transport=httpx.ASGITransport(app=app),
            headers=AUTH,
        ) as client,
    ):
        yield client, app


async def post(client, note=NOTE):
    return await client.post(PATH, json=note)
