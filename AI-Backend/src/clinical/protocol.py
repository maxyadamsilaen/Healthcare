import json
from dataclasses import dataclass
from uuid import UUID, uuid4

from .models import ClinicalNoteResult


class Failure(Exception):
    def __init__(self, status: int, code: str, retry: str | None = None):
        super().__init__(code)
        self.status, self.code, self.retry = status, code, retry


@dataclass
class Correlation:
    request: str
    trace: str
    gateway: str | None = None

    @classmethod
    def fresh(cls):
        return cls(str(uuid4()), str(uuid4()))

    def capture(self, value):
        if (
            not isinstance(value, str)
            or str(UUID(value)) != value
            or self.gateway not in (None, value)
        ):
            raise ValueError()
        self.gateway = value


def unique(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError()
        obj[key] = value
    return obj


def invalid(value):
    raise ValueError()


def decode(raw: bytes):
    return json.loads(
        raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid
    )


def parse(body, ids, mode):
    try:
        meta = body["gateway_metadata"]
        ids.capture(meta["request_id"])
        if (
            meta["mode"] != mode
            or meta["simulated"] is not (mode == "offline")
            or body["model"] != "chat-fast"
        ):
            raise ValueError()
        choices = body["choices"]
        if not isinstance(choices, list) or len(choices) != 1:
            raise ValueError()
        choice = choices[0]
        message = choice["message"]
        if message["role"] != "assistant":
            raise ValueError()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Failure(502, "gateway_error") from None
    try:
        if (
            choice["finish_reason"] != "stop"
            or message.get("tool_calls") is not None
            or message.get("refusal") is not None
            or message.get("function_call") is not None
        ):
            raise ValueError()
        content = message["content"]
        if not isinstance(content, str):
            raise ValueError()
        return ClinicalNoteResult.model_validate(decode(content.encode()), strict=True)
    except (ValueError, KeyError, RecursionError):
        raise Failure(502, "invalid_model_output") from None


def upstream(status, body, retry):
    if status == 429:
        delay = (
            retry
            if retry
            and retry.isascii()
            and retry.isdigit()
            and len(retry) <= 4
            and 0 < int(retry) <= 3600
            else None
        )
        raise Failure(429, "rate_limited", delay)
    if status == 504:
        raise Failure(504, "gateway_timeout")
    if status == 503:
        raise Failure(503, "gateway_unavailable")
    if status == 400:
        error = body.get("error") if isinstance(body, dict) else None
        code = error.get("code") if isinstance(error, dict) else None
        if code == "context_length_exceeded":
            raise Failure(422, code)
        if code == "incompatible":
            raise Failure(503, "gateway_configuration_error")
    if status in (401, 403, 404):
        raise Failure(503, "gateway_configuration_error")
    raise Failure(502, "gateway_error")
