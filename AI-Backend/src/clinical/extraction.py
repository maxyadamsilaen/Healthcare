import asyncio
import json
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from . import agent
from .prompt import AGENT_PROMPT_V1, CLINICAL_EXTRACTION_SYSTEM_PROMPT, CORRECTIONS
from .protocol import Correlation, Failure, InvalidOutput, content, validate
from .repository import Identity, Snapshot

CLINICAL_NOTE_SCHEMA = json.loads(
    Path(__file__).with_name("clinical_notes_de.json").read_text()
)


def payload(cfg, text, ids, remaining):
    budget = min(
        25000 if cfg.llm_expected_gateway_mode == "offline" else 45000,
        int(remaining * 1000) - 500,
    )
    if budget <= 0:
        raise Failure(504, "gateway_timeout")
    return dict(
        model=cfg.llm_model,
        stream=False,
        max_tokens=cfg.llm_max_tokens,
        messages=[
            dict(role="system", content=CLINICAL_EXTRACTION_SYSTEM_PROMPT),
            dict(role="user", content=text),
        ],
        response_format=dict(
            type="json_schema",
            json_schema={
                "name": "clinical_note_result",
                "strict": True,
                "schema": CLINICAL_NOTE_SCHEMA,
            },
        ),
        gateway_options=dict(
            caller_app="ai-backend",
            caller_feature="metadata_extraction",
            client_trace_id=ids.trace,
            client_request_id=ids.request,
            require_local_processing=True,
            fallback_strategy="none",
            retry=0,
            timeout_ms=budget,
        ),
    )


class Operation:
    """One event loop. Every reservation completes synchronously before the first await."""

    def __init__(self, service, note, owner, ids, end):
        self.gateway, self.repo, self.clock = (
            service.gateway,
            service.repo,
            service.clock,
        )
        self.note, self.owner, self.ids, self.end = note, owner, ids, end
        self.cfg = self.gateway.cfg
        self.limit = self.cfg.extraction_max_attempts
        self.cutoff = min(end - 1, self.clock() + self.cfg.llm_http_timeout_seconds)
        self.state = "READY"
        self.reason = self.failure = self.snapshot = self.stored = None
        self.seen: set[str] = set()
        self.events: list[tuple[str, str, str]] = []

    def guard(self, action):
        if (
            action == agent.EXTRACT
            and self.state in ("READY", "RETRYABLE_INVALID")
            and self.ids.attempts < self.limit
        ):
            return
        if (
            action == agent.SAVE
            and self.state == "VALID"
            and self.ids.saves == 0
            and self.snapshot
        ):
            return
        raise agent.protocol()

    def control(self):
        result = dict(
            status=self.state,
            attempt=self.ids.attempts,
            remaining=self.limit - self.ids.attempts,
        )
        if self.reason:
            result["reason_codes"] = [self.reason]
        return result

    def fail(self, exc):
        self.failure = exc
        self.state = "FATAL"
        return self.control()

    @contextmanager
    def timed(self, name):
        start = self.clock()
        try:
            yield
        finally:
            dt = self.clock() - start
            self.ids.timing[name] = self.ids.timing.get(name, 0) + dt

    async def request(self, routing=False, context=None, schema=None):
        ids = self.ids
        current = Correlation(ids.request, ids.trace)
        remaining = self.cutoff - self.clock()
        if not routing and not self.cfg.simulated:
            remaining -= 1  # Reserve time for the final routing request.
        data = payload(
            self.cfg, context if routing else self.note.text, current, remaining
        )
        if routing:
            if ids.calls >= self.limit + 1:
                raise agent.protocol()
            data["messages"][0]["content"] = AGENT_PROMPT_V1
            data["max_tokens"] = 48
            data["response_format"]["json_schema"].update(
                name="next_action", schema=schema
            )
            data["gateway_options"]["caller_feature"] = "agent_routing"
        elif self.reason:
            data["messages"][0]["content"] += (
                "\n"
                + CORRECTIONS[self.reason]
                + " Preserve uncertainty. Never invent missing facts."
            )
        with self.timed("routing" if routing else "extraction"):
            async with asyncio.timeout(data["gateway_options"]["timeout_ms"] / 1000):
                if routing:
                    ids.calls += 1
                else:
                    ids.gateway = None
                    ids.attempts += 1
                body = await self.gateway.complete(data, current)
        if self.clock() >= self.cutoff:
            raise Failure(504, "gateway_timeout")
        raw = content(
            body, current, self.cfg.llm_expected_gateway_mode, routing=routing
        )
        if not current.gateway or current.gateway in self.seen:
            raise Failure(502, "gateway_error")
        self.seen.add(current.gateway)
        if not routing:
            ids.gateway = current.gateway
            self.model = body["gateway_metadata"]["model"]
        if raw is None:
            raise InvalidOutput("truncated")
        return raw

    async def extract_once(self):
        self.guard(agent.EXTRACT)
        self.state = "EXTRACTING"
        try:
            raw = await self.request()
            with self.timed("validation"):
                value = validate(raw)
                self.snapshot = Snapshot(
                    self.owner,
                    self.note.language,
                    value.model_dump_json(),
                    self.ids.attempts,
                    UUID(self.ids.trace),
                    UUID(self.ids.gateway),
                    self.model,
                    datetime.now(UTC),
                )
            self.reason = None
            self.state = "VALID"
        except InvalidOutput as exc:
            self.reason = exc.reason
            self.state = "RETRYABLE_INVALID"
            if self.ids.attempts >= self.limit:
                self.state = "EXHAUSTED"
                self.failure = Failure(502, "invalid_model_output")
        except Failure as exc:
            return self.fail(exc)
        except TimeoutError:
            return self.fail(Failure(504, "gateway_timeout"))
        return self.control()

    async def persist_validated_snapshot(self):
        self.guard(agent.SAVE)
        s = self.snapshot
        if (
            s is None
            or s.owner != self.owner
            or s.trace != UUID(self.ids.trace)
            or str(s.gateway) != self.ids.gateway
            or s.attempts != self.ids.attempts
            or s.owner != Identity.bind(self.cfg, self.note, self.ids.operation)
        ):
            raise agent.protocol()
        self.state = "SAVING"
        self.ids.saves += 1
        try:
            with self.timed("validation"):
                validate(s.document)
            if self.clock() >= self.end - 0.3:
                raise Failure(504, "gateway_timeout")
            with self.timed("save"):
                self.stored = await self.repo.save(s, self.end, self.clock)
            self.state = self.stored.status.upper()
        except Failure as exc:
            return self.fail(exc)
        return self.control()


class Extractor:
    def __init__(self, gateway, clock, repo, slots=1, router=None):
        self.gateway, self.clock, self.repo, self.router = gateway, clock, repo, router
        self.available = asyncio.Semaphore(slots)
        self.capacity = slots + 1
        self.pending: dict[tuple, asyncio.Event] = {}

    async def extract(self, note, ids, end):
        owner = Identity.bind(self.gateway.cfg, note, ids.operation)
        key = (owner.principal, owner.operation)
        if key in self.pending:
            pending = self.pending[key]
            await pending.wait()
            stored = await self.repo.find(owner)
            if stored:
                return stored
            raise Failure(503, "result_store_unavailable")
        self.pending[key] = asyncio.Event()
        try:
            stored = await self.repo.find(owner)
            if stored:
                return stored
            return await self._new(note, owner, ids, end)
        finally:
            self.pending.pop(key).set()

    async def _new(self, note, owner, ids, end):
        if self.capacity <= 0:
            raise Failure(429, "extraction_busy", "2")
        self.capacity -= 1
        try:
            try:
                await asyncio.wait_for(
                    self.available.acquire(), min(2, max(0, end - self.clock()))
                )
            except TimeoutError:
                raise Failure(429, "extraction_busy", "2") from None
            try:
                op = Operation(self, note, owner, ids, end)
                remaining = op.cutoff - self.clock()
                if remaining <= 0:
                    raise Failure(504, "gateway_timeout")
                async with asyncio.timeout(remaining):
                    await self.gateway.check()
                return await agent.run(op, self.router)
            finally:
                self.available.release()
        finally:
            self.capacity += 1
