import asyncio
import json
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from . import agent
from .demo import permitted
from .prompt import AGENT_PROMPT_V2, CLINICAL_EXTRACTION_SYSTEM_PROMPT, CORRECTIONS
from .protocol import Correlation, Failure, InvalidOutput, content, validate
from .repository import Identity, Snapshot

CLINICAL_NOTE_SCHEMA = json.loads(
    Path(__file__).with_name("clinical_notes_de.json").read_text()
)


def payload(cfg, text, ids, remaining):
    budget = min(
        45000,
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
            require_local_processing=False,
            fallback_strategy="none",
            retry=0,
            timeout_ms=budget,
        ),
    )


class Operation:
    """One event loop. Set the in-flight state before awaiting the persistent reservation."""

    def __init__(self, service, note, owner, ids, end):
        self.gateway, self.repo, self.clock = (
            service.gateway,
            service.repo,
            service.clock,
        )
        self.note, self.owner, self.ids, self.end = note, owner, ids, end
        self.cfg = self.gateway.cfg
        self.limit = ids.limit
        self.cutoff = min(end - 1, self.clock() + self.cfg.llm_http_timeout_seconds)
        self.state = "READY"
        self.reason = self.failure = self.snapshot = self.stored = None
        self.seen: set[str] = set()
        self.events: list[tuple[str, str, str]] = []

    def guard(self, action):
        if (
            action == agent.EXTRACT
            and self.state in ("READY", "RETRYABLE_INVALID")
            and self.ids.used < self.limit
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
            attempt=self.ids.used,
            remaining=self.limit - self.ids.used,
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
        if not routing:
            if remaining <= 0.5:
                raise Failure(504, "gateway_timeout")
            with self.timed("reserve"):
                await self.repo.reserve(self.owner, ids)
            remaining = self.cutoff - self.clock()
        data = payload(
            self.cfg, context if routing else self.note.text, current, remaining
        )
        if routing:
            if ids.calls >= self.limit:
                raise agent.protocol()
            data["messages"][0]["content"] = AGENT_PROMPT_V2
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
            body,
            current,
            self.cfg.llm_expected_gateway_mode,
            routing=routing,
            simulated=self.cfg.simulated,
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
                    self.ids.used,
                    UUID(self.ids.trace),
                    UUID(self.ids.gateway),
                    self.model,
                    datetime.now(UTC),
                    self.ids.execution,
                    self.cfg.llm_expected_gateway_mode,
                )
            self.validated = self.snapshot
            self.reason = None
            self.state = "VALID"
        except InvalidOutput as exc:
            self.reason = exc.reason
            self.state = "RETRYABLE_INVALID"
            if self.ids.used >= self.limit:
                self.state = "EXHAUSTED"
                self.failure = Failure(502, "invalid_model_output")
        except Failure as exc:
            return self.fail(exc)
        except TimeoutError:
            return self.fail(Failure(504, "gateway_timeout"))
        return self.control()

    def check_snapshot(self):
        self.guard(agent.SAVE)
        s = self.snapshot
        if (
            s is None
            or s.owner != self.owner
            or s.trace != UUID(self.ids.trace)
            or str(s.gateway) != self.ids.gateway
            or s.attempts != self.ids.used
            or s is not self.validated
            or s.execution != self.ids.execution
            or s.mode != self.cfg.llm_expected_gateway_mode
            or s.model != self.model
            or s.model != self.cfg.vendor_model
            or s.schema != "de-v1"
            or s.language != self.note.language
            or s.owner != Identity.bind(self.cfg, self.note, self.ids.operation)
        ):
            raise agent.protocol()
        return s

    async def persist_validated_snapshot(self):
        s = self.check_snapshot()
        self.state = "SAVING"
        self.ids.saves += 1
        try:
            with self.timed("validation"):
                validate(s.document)
            if self.clock() >= self.end - 0.3:
                raise Failure(504, "gateway_timeout")
            with self.timed("save"):
                self.stored = await self.repo.save(s, self.end, self.clock)
            if self.stored.transaction_seconds is not None:
                self.ids.timing["transaction"] = self.stored.transaction_seconds
            self.state = self.stored.status.upper()
        except Failure as exc:
            return self.fail(exc)
        return self.control()


class Extractor:
    def __init__(self, gateway, clock, repo, slots=1, router=None, allow=permitted):
        self.allow = allow
        self.gateway, self.clock, self.repo, self.router = gateway, clock, repo, router
        self.available = asyncio.Semaphore(slots)
        self.capacity = slots + 1
        self.pending: dict[tuple, tuple[bytes, asyncio.Event]] = {}

    async def extract(self, note, ids, end):
        owner = Identity.bind(self.gateway.cfg, note, ids.operation)
        key = (owner.principal, owner.operation)
        start = self.clock()
        try:
            pending = self.pending.get(key)
            if pending:
                fingerprint, event = pending
                if owner.fingerprint != fingerprint:
                    raise Failure(409, "idempotency_conflict")
                try:
                    await asyncio.wait_for(
                        event.wait(), min(3, max(0, end - self.clock()))
                    )
                except TimeoutError:
                    raise Failure(429, "operation_busy", "2") from None
            stored = await self.repo.claim(owner, ids, waiting=pending is not None)
            if stored:
                return stored
        finally:
            ids.timing["claim"] = self.clock() - start
        event = asyncio.Event()
        self.pending[key] = (owner.fingerprint, event)
        try:
            try:
                stored = await self._new(note, owner, ids, end)
                ids.state = "SAVED"
                return stored
            except (Exception, asyncio.CancelledError) as exc:
                reason = (
                    exc if isinstance(exc, Failure) else Failure(503, "interrupted")
                )
                if isinstance(exc, TimeoutError):
                    reason = Failure(504, "gateway_timeout")
                try:
                    await self.repo.interrupt(owner, ids, reason)
                except Failure:
                    if not isinstance(exc, asyncio.CancelledError):
                        raise
                raise
        finally:
            self.pending.pop(key)
            event.set()

    async def _new(self, note, owner, ids, end):
        if not self.allow(note):
            raise Failure(403, "synthetic_demo_only")
        if self.capacity <= 0:
            raise Failure(429, "extraction_busy", "2")
        self.capacity -= 1
        start = self.clock()
        try:
            try:
                await asyncio.wait_for(
                    self.available.acquire(), min(2, max(0, end - self.clock()))
                )
            except TimeoutError:
                raise Failure(429, "extraction_busy", "2") from None
            finally:
                ids.timing["slot"] = self.clock() - start
            try:
                op = Operation(self, note, owner, ids, end)
                remaining = op.cutoff - self.clock()
                if remaining <= 0:
                    raise Failure(504, "gateway_timeout")
                with op.timed("readiness"):
                    async with asyncio.timeout(remaining):
                        await self.gateway.check()
                return await agent.run(op, self.router)
            finally:
                self.available.release()
        finally:
            self.capacity += 1
