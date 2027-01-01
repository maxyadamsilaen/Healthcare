import asyncio
from datetime import UTC, datetime
from typing import Any, Protocol

from gateway.domain.contracts import Fault, estimate_input
from gateway.domain.policy import Target, plan


class Provider(Protocol):
    async def complete(self, target: Target, payload: dict, timeout: float) -> dict: ...
    async def open_stream(
        self, target: Target, payload: dict, timeout: float
    ) -> Any: ...


def account(row, usage):
    if not usage:
        return
    for column, key in [
        ("inputs", "prompt_tokens"),
        ("outputs", "completion_tokens"),
        ("cached", "cached_tokens"),
    ]:
        n = (
            (usage.get("prompt_tokens_details") or {}) if column == "cached" else usage
        ).get(key)
        if type(n) is int and 0 <= n < 2**63:
            row[column] = n


class Engine:
    def __init__(
        self, reg, mode, provider: Provider, logger, clock, counter=estimate_input
    ):
        self.reg, self.mode, self.provider, self.logger, self.clock = (
            reg,
            mode,
            provider,
            logger,
            clock,
        )
        self.ready: set[str] = set()
        self.counter = counter
        self.refresh: Any = None
        self.slots = asyncio.Semaphore(reg.slots)
        self.simulated = False
        self.successful = False


class Run:
    def __init__(self, e, client, req, rid):
        self.e, self.client, self.req = e, client, req
        o = req.gateway_options
        self.start = e.clock()
        self.end = self.start + (o.timeout_ms or e.reg.deadline) / 1000
        self.row: dict[str, Any] = dict(
            request_id=rid,
            principal=client.id,
            trace=o.client_trace_id or rid,
            client_request_id=o.client_request_id,
            app=o.caller_app,
            feature=o.caller_feature,
            alias=req.model,
            started=datetime.now(UTC),
            version=e.reg.version,
            mode=e.mode,
            simulated=e.simulated,
            provider=e.mode,
            status="cancelled",
            attempts=[],
            skips={},
        )
        self.stream: Any = None
        self.held = False
        self.finished = False
        self.closed = False
        self.interrupted = False

    def metadata(self):
        r = self.row
        return {
            k: r[k]
            for k in (
                "request_id",
                "trace",
                "model",
                "provider",
                "deployment",
                "mode",
                "simulated",
            )
        } | dict(
            attempts=len(r["attempts"]),
            fallback=False,
        )

    def normalize(self, data):
        r = self.row
        result = dict(
            id="chatcmpl-" + r["request_id"],
            object="chat.completion.chunk" if self.req.stream else "chat.completion",
            created=int(r["started"].timestamp()),
            model=r["alias"],
            choices=data["choices"],
        )
        for choice in result["choices"]:
            choice.setdefault("finish_reason", None)
            choice.pop("provider_specific_fields", None)
            if "message" in choice:
                choice["message"].setdefault("content", None)
        if data.get("usage") is not None:
            result["usage"] = data["usage"]
            account(r, data["usage"])
        return result

    async def read(self):
        try:
            async with asyncio.timeout(self.until - self.e.clock()):
                data = await anext(self.stream)
        except StopAsyncIteration:
            if not self.finished:
                raise Fault(502, "unfinished_stream") from None
            return None
        except TimeoutError:
            raise Fault(504, "timeout") from None
        except Exception:
            raise Fault(502, "broken_stream") from None
        for c in data["choices"]:
            if c.get("finish_reason"):
                self.finished = True
            if "ttft" not in self.row and (
                c["delta"].get("content") or c["delta"].get("tool_calls")
            ):
                self.row["ttft"] = self.elapsed(self.start)
        return self.normalize(data)

    def elapsed(self, start):
        return round((self.e.clock() - start) * 1000, 3)

    async def execute(self):
        try:
            return await self.attempts()
        except asyncio.CancelledError:
            self.interrupted = True
            raise
        except TimeoutError:
            self.row.update(status="failed", error="deadline")
            raise Fault(504, "deadline") from None
        except Fault as err:
            self.row.update(status="failed", error=err.code)
            raise
        finally:
            if not self.stream or self.row["status"] == "failed" or self.interrupted:
                await self.close()

    async def attempts(self):
        e, r = self.e, self.row
        async with asyncio.timeout(self.end - e.clock()):
            await e.slots.acquire()
        self.held = True
        if e.refresh:
            async with asyncio.timeout(self.end - e.clock()):
                await e.refresh()
        t = plan(e.reg, self.client, self.req, e.ready, r["skips"], e.counter)
        self.tick = e.clock()
        self.until = min(self.end, self.tick + t.timeout / 1000)
        budget = self.until - self.tick
        if budget <= 0:
            raise Fault(504, "deadline")
        r.update(model=t.model, deployment=t.id)
        r["attempts"].append(
            dict(
                ordinal=1,
                deployment=t.id,
                model=t.model,
                kind="initial",
                status="cancelled",
            )
        )
        try:
            async with asyncio.timeout(budget):
                if self.req.stream:
                    self.stream = await e.provider.open_stream(
                        t, self.req.payload(), budget
                    )
                    return await self.read()
                data = await e.provider.complete(t, self.req.payload(), budget)
                result = self.normalize(data)
                r["status"] = "success"
                e.successful = True
                return result | {"gateway_metadata": self.metadata()}
        except TimeoutError:
            raise Fault(504, "timeout") from None
        except Fault:
            raise
        except Exception:
            raise Fault(502, "provider_failure") from None

    async def chunks(self, first):
        try:
            item = first
            while item is not None:
                yield item
                item = await self.read()
            yield self.normalize({"choices": []}) | {
                "gateway_metadata": self.metadata()
            }
            self.row["status"] = "success"
            self.e.successful = True
        except Fault as err:
            self.row.update(status="partial", error=err.code)
            yield err.body(self.row["request_id"])
        finally:
            await self.close()

    async def close(self):
        if self.closed:
            return
        self.closed = True
        r = self.row
        if self.held:
            self.e.slots.release()
        if r["attempts"]:
            a = r["attempts"][-1]
            if "duration" not in a:
                a.update(
                    duration=self.elapsed(self.tick),
                    status=r["status"],
                    error=r.get("error"),
                )
        r["duration"] = self.elapsed(self.start)
        self.e.logger.submit(r)
        if self.stream is not None:
            await self.stream.aclose()
