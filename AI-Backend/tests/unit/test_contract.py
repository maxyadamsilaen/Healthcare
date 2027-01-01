import hashlib
import json
from uuid import UUID

import jsonschema
import pytest
from pydantic import ValidationError

from clinical.api import PATH, create
from clinical.config import Settings
from clinical.extraction import CLINICAL_NOTE_SCHEMA as SCHEMA
from clinical.extraction import payload
from clinical.models import ClinicalNoteResult
from clinical.protocol import Correlation, Failure, parse
from tests.support import NOTE, NOTES, RESULTS, Stub, envelope, harness, post, result


def normalize(node, refs):
    if "$ref" in node:
        return normalize(refs[node["$ref"].split("/")[-1]], refs)
    if "anyOf" in node:
        return {"type": [v["type"] for v in node["anyOf"]]}
    out = {k: v for k, v in node.items() if k not in ("title", "$defs")}
    if "properties" in out:
        out["properties"] = {
            k: normalize(v, refs) for k, v in out["properties"].items()
        }
    if "items" in out:
        out["items"] = normalize(out["items"], refs)
    return out


def test_parity():
    model = ClinicalNoteResult.model_json_schema()
    api = create().openapi()
    refs = api["components"]["schemas"]
    op = api["paths"][PATH]["post"]
    assert (
        normalize(model, model["$defs"])
        == normalize(
            op["responses"]["200"]["content"]["application/json"]["schema"], refs
        )
        == SCHEMA
    )
    assert op["requestBody"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "ClinicalNoteIn"
    )
    for data in [result(), *RESULTS]:
        jsonschema.Draft202012Validator(SCHEMA).validate(data)
        assert ClinicalNoteResult.model_validate(data).model_dump() == data


@pytest.mark.parametrize(
    "bad",
    [{k: v for k, v in result().items() if k != field} for field in result()]
    + [result() | {field: [1]} for field in result()]
    + [
        result() | dict(extra=1),
        *[
            result(meds=[m])
            for m in [
                {"name": "x", "status": "active"},
                {"name": "x", "dose": 12, "status": "active"},
                {"name": "x", "dose": None, "status": "other"},
                RESULTS[-1]["medications"][0] | {"bad": 0},
            ]
        ],
    ],
)
def test_invalid_output(bad):
    assert not jsonschema.Draft202012Validator(SCHEMA).is_valid(bad)
    with pytest.raises(ValidationError):
        ClinicalNoteResult.model_validate(bad)
    with pytest.raises(Failure):
        ids = Correlation.fresh()
        parse(envelope(bad, trace=ids.trace, simulated=False), ids, "gemini")


@pytest.mark.parametrize(
    "changes",
    [
        dict(id=""),
        dict(text=" "),
        dict(id=" "),
        dict(id=1),
        dict(text=None),
        dict(language="en"),
        dict(text="x" * 20001),
        dict(id="a" * 129),
        *[
            {k: "SENTINEL"}
            for k in (
                "template_id",
                "output_schema",
                "prompt_template",
                "context",
                "url",
                "model",
                "gateway_options",
                "local_only",
            )
        ],
    ],
)
async def test_invalid_input(changes):
    stub = Stub()
    async with harness(stub) as (client, _):
        res = await post(client, NOTE | changes)
        assert res.status_code == 422 and "SENTINEL" not in res.text and not stub.posts


async def test_raw_input():
    stub = Stub()
    async with harness(stub) as (c, _):
        for key in NOTE:
            assert (
                await post(c, {k: v for k, v in NOTE.items() if k != key})
            ).status_code == 422
        for raw, status in [
            (b"[]", 422),
            (b"null", 422),
            (b"\xff", 400),
            (b'{"x":1,"x":2}', 400),
            (b"NaN", 400),
            (b"{}" + b" " * 262142, 422),
        ]:
            assert (
                await c.post(
                    PATH, content=raw, headers={"content-type": "application/json"}
                )
            ).status_code == status

        async def chunks():
            yield b" " * 262144
            yield b"a"

        for length in ({}, {"content-length": "2"}):
            assert (
                await c.post(
                    PATH,
                    content=chunks(),
                    headers={"content-type": "application/json", **length},
                )
            ).status_code == 413
        assert (await c.post(PATH, files={"file": b"test"})).status_code == 415
        assert not stub.posts


@pytest.mark.parametrize(
    "note",
    NOTES
    + [NOTE | dict(id="a", text="ü"), NOTE | dict(id="x" * 128, text="😀" * 20000)],
)
async def test_payload(note):
    stub = Stub()
    async with harness(stub) as (client, _):
        res = await post(client, note)
        assert res.status_code == 200 and res.json() == RESULTS[-1]
        assert (
            res.headers["x-simulated"] == "true"
            and res.headers["cache-control"] == "no-store"
        )
        assert [r.url.path for r in stub.calls] == [
            "/health",
            "/health/readiness",
            "/v1/models",
            "/v1/chat/completions",
        ]
        req = stub.posts[0]
        assert (
            req.headers["authorization"] == "Bearer GATEWAY_SENTINEL"
            and "CALLER_SENTINEL" not in req.content.decode()
        )
        data = json.loads(req.content)
        assert (
            data["model"] == "chat-fast"
            and data["stream"] is False
            and data["max_tokens"] == 512
        )
        system, user = data["messages"]
        assert (
            system["role"] == "system"
            and hashlib.sha256(system["content"].encode()).hexdigest()
            == "5dca335b74f778b4e438e65e0643eaea0d44da76557aa4c18c9074166640a818"
        )
        assert user == dict(role="user", content=note["text"])
        assert data["response_format"]["json_schema"]["schema"] == SCHEMA
        assert data["gateway_options"] == dict(
            caller_app="ai-backend",
            caller_feature="metadata_extraction",
            client_trace_id=res.headers["x-trace-id"],
            client_request_id=res.headers["x-request-id"],
            timeout_ms=45000,
            require_local_processing=False,
            retry=0,
            fallback_strategy="none",
        )
        assert (
            len(
                {
                    UUID(res.headers[k])
                    for k in ("x-trace-id", "x-request-id", "x-gateway-request-id")
                }
            )
            == 3
        )


def test_budget():
    assert (
        payload(Settings(), "x", Correlation.fresh(), 2)["gateway_options"][
            "timeout_ms"
        ]
        == 1500
    )
    with pytest.raises(Failure):
        payload(Settings(), "x", Correlation.fresh(), 0.2)


async def test_fake_clock():
    from itertools import chain, repeat
    from unittest.mock import AsyncMock

    import httpx

    from clinical.extraction import Extractor
    from clinical.gateway import Gateway
    from clinical.models import ClinicalNoteIn

    for ticks, code in [([1], 429), ([0, 1.5], 504), ([0, 0, 0, 0, 3], 504)]:
        stub = Stub()
        stub.simulated = False
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(stub.handle)
        ) as client:
            extractor = Extractor(
                Gateway(
                    Settings(
                        _env_file=None,
                        ai_backend_api_key="a",
                        llm_gateway_api_key="b",
                        results_fingerprint_key="k" * 32,
                    ),
                    client,
                ),
                chain([0, 0, 0, 0], ticks, repeat(3)).__next__,
                AsyncMock(claim=AsyncMock(return_value=None)),
            )
            if code == 429:
                await extractor.available.acquire()
                ticks[0] = 3
            with pytest.raises(Failure) as exc:
                await extractor.extract(ClinicalNoteIn(**NOTE), Correlation.fresh(), 2)
            assert exc.value.status == code and extractor.capacity == 2
