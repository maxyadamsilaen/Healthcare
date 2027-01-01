import json
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from pydantic import ValidationError

from .models import ClinicalNoteResult


class Failure(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        retry: str | None = None,
        *,
        transient: bool = False,
    ):
        super().__init__(code)
        self.transient = transient
        self.status, self.code, self.retry = status, code, retry


@dataclass
class Correlation:
    request: str
    trace: str
    gateway: str | None = None

    attempts: int = 0
    calls: int = 0
    operation: UUID = field(default_factory=uuid4)
    timing: dict[str, float] = field(default_factory=dict)
    source: str = "none"
    saves: int = 0
    used: int = 0
    limit: int = 10
    execution: UUID = field(default_factory=uuid4)
    sources: list[str] = field(default_factory=list)
    state: str = "NEW"

    @classmethod
    def fresh(cls):
        return cls(str(uuid4()), str(uuid4()))

    def capture(self, value):
        if (
            not isinstance(value, str)
            or str(UUID(value)) != value
            or UUID(value).version != 4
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


class InvalidOutput(Failure):
    def __init__(self, reason):
        super().__init__(502, "invalid_model_output")
        self.reason = reason


def content(body, ids, mode, *, routing=False):
    try:
        meta = body["gateway_metadata"]
        ids.capture(meta["request_id"])
        if (
            meta["trace"] != ids.trace
            or meta["mode"] != mode
            or meta["simulated"] is not (mode == "offline")
            or body["model"] != "chat-fast"
            or type(meta["attempts"]) is not int
            or meta["attempts"] != 1
            or meta["fallback"] is not False
            or (meta["model"], meta["deployment"])
            not in (
                (("synthetic-small", "a"), ("synthetic-small", "b"))
                if mode == "offline"
                else (("gemma3:4b", "small"),)
            )
        ):
            raise ValueError()
        choices = body["choices"]
        if not isinstance(choices, list) or len(choices) != 1:
            raise ValueError()
        choice = choices[0]
        message = choice["message"]
        if message["role"] != "assistant" or any(
            message.get(k) is not None
            for k in ("tool_calls", "function_call", "refusal")
        ):
            raise ValueError()
        if choice["finish_reason"] == "length" and not routing:
            return None
        if choice["finish_reason"] != "stop" or not isinstance(message["content"], str):
            raise ValueError()
        return message["content"]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Failure(502, "gateway_error") from None


def validate(raw):
    try:
        obj = decode(raw.encode())
    except (ValueError, RecursionError):
        raise InvalidOutput("invalid_json") from None
    try:
        return ClinicalNoteResult.model_validate(obj, strict=True)
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_context=False)
        reason = "invalid_structure"
        for error in errors:
            loc = error["loc"]
            if (
                len(loc) == 3
                and loc[0] == "medications"
                and loc[-1] == "dose"
                and error["type"] == "string_type"
            ):
                reason = "invalid_dose_type"
                break
            reason = {
                "missing": "missing_field",
                "extra_forbidden": "extra_field",
                "literal_error": "invalid_status",
                "value_error": "blank_string",
            }.get(error["type"], reason)
        raise InvalidOutput(reason) from None


def parse(body, ids, mode):
    raw = content(body, ids, mode)
    if raw is None:
        raise InvalidOutput("truncated")
    return validate(raw)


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
    raise Failure(502, "gateway_error", transient=status >= 500)
