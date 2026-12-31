import hmac
from typing import Literal

from pydantic import Field, PositiveInt

from gateway.domain.contracts import Fault, Name, Strict, estimate_input, token_budget


class Client(Strict):
    id: Name
    key: Name
    aliases: list[Name]
    active: bool
    audit: bool


class Target(Strict):
    id: Name
    provider: Literal["mock", "ollama", "groq", "openrouter"]
    endpoint: Name
    model: str = Field(pattern=r"^[A-Za-z0-9_./:-]+$")
    credential: Name
    local: bool
    priority: PositiveInt
    active: bool = True
    caps: list[Literal["tools", "stream", "json_schema", "json_object"]]
    context: PositiveInt = 65536
    quota: PositiveInt | None = None
    timeout: PositiveInt = 15000
    input_rate: float | None = Field(None, ge=0)
    output_rate: float | None = Field(None, ge=0)


class Registry(Strict):
    version: Name
    aliases: dict[Name, list[Name]]
    targets: list[Target]
    deadline: PositiveInt = 30000
    limit: PositiveInt = 4
    failovers: int = Field(1, ge=0)
    fallbacks: int = Field(2, ge=0)
    slots: PositiveInt = 12


def authenticate(keys, header):
    for key, client in keys.items():
        if (
            hmac.compare_digest(("Bearer " + key).encode(), header.encode())
            and client.active
        ):
            return client
    raise Fault(401, "invalid_key")


def validate(reg, clients, env, mode, allow, confirmed):
    keys = {}
    ids = {t.id for t in reg.targets}
    if (
        len(ids) != len(reg.targets)
        or ids.intersection(reg.aliases)
        or not reg.aliases
        or any(not refs or set(refs) - ids for refs in reg.aliases.values())
    ):
        raise ValueError("registry")
    if len({c.id for c in clients}) != len(clients):
        raise ValueError("principal")
    for c in clients:
        key = env.get(c.key)
        if not key or key in keys or set(c.aliases) - reg.aliases.keys():
            raise ValueError("client config")
        keys[key] = c
    for t in reg.targets:
        pair = (t.provider, t.endpoint)
        if mode == "offline":
            ok = (
                t.local
                and pair == ("mock", "fixture")
                and t.credential in ("MOCK_A", "MOCK_B")
            )
        elif mode == "ollama":
            ok = (
                t.local
                and pair == ("ollama", "host")
                and t.credential == "OLLAMA_LOCAL"
                and "cloud" not in t.model.lower()
            )
        else:
            approved = (
                t.provider == "groq"
                and confirmed
                and t.model
                in ("openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b")
            ) or (
                t.provider == "openrouter"
                and t.model
                in ("openrouter/free", "meta-llama/llama-3.3-70b-instruct:free")
            )
            ok = (
                mode == "cloud_free"
                and allow
                and approved
                and not t.local
                and t.endpoint == t.provider
                and t.quota
                and t.credential == t.provider.upper() + "_API_KEY"
                and env.get(t.credential)
                and env[t.credential] not in keys
            )
        if not ok:
            raise ValueError("provider policy")
    return keys


def plan(reg, client, req, rng, ready, secrets, skips, counter=estimate_input):
    o = req.gateway_options
    if (o.timeout_ms or 0) > reg.deadline:
        raise Fault(422, "timeout_ms")
    names = [req.model, *o.fallback_models]
    for name in names:
        if name not in reg.aliases:
            raise Fault(404, "unknown_alias")
        if name not in client.aliases:
            raise Fault(403, "forbidden")
    features, material = req.needs(), req.input_material()
    overflow = False
    seen: set[tuple[str, str, str]] = set()
    result = []
    incompatible = False
    targets = {t.id: t for t in reg.targets}
    for name in names:
        group: list[Target] = []
        for ref in reg.aliases[name]:
            t = targets[ref]
            identity = t.endpoint, t.model, secrets[t.credential]
            if not t.active or t.id not in ready:
                reason = "unavailable"
            elif (o.require_local_processing and not t.local) or features.difference(
                t.caps
            ):
                incompatible = True
                reason = "incompatible"
            elif token_budget(t, req, material, counter) > t.context:
                overflow = True
                reason = "context_length_exceeded"
            elif identity in seen or any(
                (v.endpoint, v.model, secrets[v.credential]) == identity for v in group
            ):
                reason = "duplicate"
            else:
                group.append(t)
                continue
            skips[ref] = reason
        rng.shuffle(group)
        group.sort(key=lambda t: t.priority)
        if o.fallback_strategy != "auto":
            group = group[:1]
        seen.update((v.endpoint, v.model, secrets[v.credential]) for v in group)
        result.extend(group)
    if not result:
        if overflow:
            raise Fault(400, "context_length_exceeded")
        raise Fault(400, "incompatible") if incompatible else Fault(503, "unavailable")
    counts = {"failover": reg.failovers, "fallback": reg.fallbacks}
    yield result[0], "initial"
    models = {(result[0].provider, result[0].model)}
    for t in result[1:]:
        model = (t.provider, t.model)
        kind = "failover" if model in models else "fallback"
        if counts[kind]:
            counts[kind] -= 1
            models.add(model)
            yield t, kind
        else:
            skips[t.id] = "budget"
