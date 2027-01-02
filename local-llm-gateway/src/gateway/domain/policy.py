import hmac
from typing import Literal

from pydantic import PositiveInt

from gateway.domain.contracts import Fault, Name, Strict, estimate_input, token_budget

MODELS = {"gemini": "gemini-3.5-flash-lite", "openai": "gpt-6-luna"}
BASES = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openai": "https://api.openai.com/v1",
}


class Client(Strict):
    id: Name
    key: Name
    aliases: list[Name]
    active: bool
    audit: bool


class Target(Strict):
    id: Name
    provider: Literal["gemini", "openai"]
    model: str
    credential: Name
    active: bool = True
    caps: list[Literal["tools", "stream", "json_schema", "json_object"]]
    context: PositiveInt = 65536
    timeout: PositiveInt = 45000


class Registry(Strict):
    version: Name
    aliases: dict[Name, list[Name]]
    targets: list[Target]
    deadline: PositiveInt = 45000
    slots: PositiveInt = 12


def authenticate(keys, header):
    for key, client in keys.items():
        if (
            hmac.compare_digest(("Bearer " + key).encode(), header.encode())
            and client.active
        ):
            return client
    raise Fault(401, "invalid_key")


def validate(reg, clients, env, mode):
    keys = {}
    (target,) = reg.targets
    if (
        target.id != mode
        or target.provider != mode
        or target.model != MODELS[mode]
        or target.credential != mode.upper() + "_API_KEY"
        or reg.aliases != {a: [mode] for a in ("chat-fast", "chat-smart", "chat-auto")}
    ):
        raise ValueError("provider policy")
    if len({c.id for c in clients}) != len(clients):
        raise ValueError("principal")
    for c in clients:
        key = env.get(c.key)
        if not key or key in keys or set(c.aliases) - reg.aliases.keys():
            raise ValueError("client config")
        keys[key] = c
    return keys


def plan(reg, client, req, ready, skips, counter=estimate_input):
    o = req.gateway_options
    if (o.timeout_ms or 0) > reg.deadline:
        raise Fault(422, "timeout_ms")
    for name in [req.model, *o.fallback_models]:
        if name not in reg.aliases:
            raise Fault(404, "unknown_alias")
        if name not in client.aliases:
            raise Fault(403, "forbidden")
    if o.retry or o.fallback_strategy != "none" or o.fallback_models:
        raise Fault(400, "single_attempt_required")
    (t,) = reg.targets
    if o.expected_provider not in (None, t.provider) or o.expected_model not in (
        None,
        t.model,
    ):
        raise Fault(409, "target_mismatch")
    if not t.active or t.id not in ready:
        skips[t.id] = "unavailable"
        raise Fault(503, "unavailable")
    if o.require_local_processing or req.needs().difference(t.caps):
        raise Fault(400, "incompatible")
    if token_budget(t, req, req.input_material(), counter) > t.context:
        raise Fault(400, "context_length_exceeded")
    return t
