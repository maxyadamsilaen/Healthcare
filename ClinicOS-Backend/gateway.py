"""Optional adapter for the Healthcare loopback gateway."""

import os
from uuid import uuid4

import httpx


def connect(http: httpx.Client):
    key = os.getenv("LLM_GATEWAY_API_KEY")
    if not key or os.getenv("LLM_REQUIRE_LOCAL_PROCESSING", "").lower() in {"true", "yes", "1"}:
        raise OSError("Live mode needs a gateway key and permission for cloud processing")
    headers = {"Authorization": f"Bearer {key}"}
    expected = {
        "mode": "gemini",
        "provider": "gemini",
        "model": "gemini-3.5-flash-lite",
        "simulated": False,
    }

    def send(path, payload=None):
        try:
            response = http.request(
                "POST" if payload else "GET",
                path,
                json=payload,
                headers=headers if path.startswith("/v1/") else {},
            )
            response.raise_for_status()
            body = response.json()
            if not isinstance(body, dict):
                raise TypeError()
            return body, response.headers.get("x-request-id")
        except httpx.HTTPStatusError as exc:
            raise OSError(f"Gateway HTTP {exc.response.status_code}") from None
        except (httpx.HTTPError, ValueError, TypeError):
            raise OSError("Gateway unavailable or malformed response") from None

    for path in ("/health", "/health/readiness"):
        info, _ = send(path)
        if not (expected | {"processing": "cloud"}).items() <= info.items():
            raise OSError("Unexpected gateway configuration")
        if path.endswith("readiness") and info.get("ready") is not True:
            raise OSError("Gateway not ready")
    catalog, _ = send("/v1/models")
    models = catalog.get("data")
    if not isinstance(models, list) or not any(
        m.get("id") == "chat-fast" for m in models if isinstance(m, dict)
    ):
        raise OSError("Missing chat-fast alias")

    def complete(request):
        trace = str(uuid4())
        options = {
            "caller_app": "clinicos",
            "caller_feature": "metadata_extraction",
            "client_trace_id": trace,
            "client_request_id": str(uuid4()),
            "require_local_processing": False,
            "timeout_ms": 45000,
            "retry": 0,
            "fallback_strategy": "none",
        }
        body, rid = send("/v1/chat/completions", request | {"gateway_options": options})
        metadata = expected | {
            "trace": trace,
            "request_id": rid,
            "deployment": "gemini",
            "attempts": 1,
            "fallback": False,
        }
        try:
            if (
                not rid
                or body["model"] != "chat-fast"
                or not metadata.items() <= body["gateway_metadata"].items()
            ):
                raise ValueError()
            (choice,) = body["choices"]
            msg = choice["message"]
            if (
                choice["finish_reason"] != "stop"
                or msg["role"] != "assistant"
                or msg.get("refusal")
            ):
                raise ValueError()
            usage = body.get("usage") or {}
            if not isinstance(msg["content"], str) or not isinstance(usage, dict):
                raise TypeError()
            return msg["content"], usage
        except (KeyError, AttributeError, TypeError, ValueError):
            raise OSError("Invalid gateway completion") from None

    return complete
