import json
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx

from clinical.api import PATH, create
from clinical.config import Settings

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
        flags=["Anwendung offen"],
    ),
    result(
        meds=[
            med("Ramipril", "5mg", "active"),
            med("Amlodipin", "5mg", "stopped"),
            med("HCT", "12.5mg", "uncertain"),
        ],
        warnings=["Knöchelödeme"],
        flags=["Umstellung nur besprochen"],
    ),
    result(
        actions=["Nachkontrolle am kommenden Dienstag"],
        flags=["Bericht fehlt", "Keine neuen Arzneien bekannt laut Angehörigem"],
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


def envelope(value=None, mode="offline"):
    return dict(
        model="chat-fast",
        gateway_metadata=dict(
            request_id=str(uuid4()), mode=mode, simulated=mode == "offline"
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
            return await self.response(req)
        if isinstance(self.response, Exception):
            raise self.response
        return (
            self.response
            if self.response is not None
            else httpx.Response(200, json=envelope(mode=self.mode))
        )


@asynccontextmanager
async def harness(stub=None, slots=1, **options):
    cfg = Settings(
        _env_file=None,
        **(
            dict(
                ai_backend_api_key="CALLER_SENTINEL",
                llm_gateway_api_key="GATEWAY_SENTINEL",
            )
            | options
        ),
    )
    app = create(
        cfg, httpx.MockTransport(stub.handle) if stub else None, test_slots=slots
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
