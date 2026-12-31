import asyncio
import json
from pathlib import Path

from .prompt import CLINICAL_EXTRACTION_SYSTEM_PROMPT
from .protocol import Failure, parse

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


class Extractor:
    def __init__(self, gateway, clock, slots=1):
        self.gateway, self.clock = gateway, clock
        self.available = asyncio.Semaphore(slots)
        self.capacity = slots + 1

    async def extract(self, note, ids, end):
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
                cfg = self.gateway.cfg
                remaining = min(end - self.clock() - 1, cfg.llm_http_timeout_seconds)
                if remaining <= 0:
                    raise Failure(504, "gateway_timeout")
                cutoff = self.clock() + remaining
                async with asyncio.timeout(remaining):
                    await self.gateway.check()
                    body = await self.gateway.complete(
                        payload(cfg, note.text, ids, cutoff - self.clock()), ids
                    )
                result = parse(body, ids, cfg.llm_expected_gateway_mode)
                if self.clock() >= end:
                    raise Failure(504, "gateway_timeout")
                return result
            finally:
                self.available.release()
        finally:
            self.capacity += 1
