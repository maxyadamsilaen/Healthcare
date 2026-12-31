"""Strands converts each validated proposal to exactly one registered tool call."""

import json
from uuid import uuid4

from strands import Agent, tool
from strands.hooks import AfterToolCallEvent, BeforeToolCallEvent
from strands.models.model import Model
from strands.tools.executors import SequentialToolExecutor

from .prompt import AGENT_PROMPT_V1
from .protocol import Failure, decode

EXTRACT = "metadata_extraction"
SAVE = "save_result"
ACTION_SCHEMA = {
    "type": "object",
    "properties": {"action": {"type": "string", "enum": [EXTRACT, SAVE]}},
    "required": ["action"],
    "additionalProperties": False,
}
TERMINAL = {"FATAL", "EXHAUSTED", "SAVED", "ALREADY_SAVED"}


def protocol():
    return Failure(502, "agent_protocol_error")


def proposal(text, valid):
    # A deliberate stop after validation is a workflow error. Corrupt JSON is not.
    if valid and text.strip().lower() in (
        "stop",
        "done",
        "finish",
        "end_turn",
        "saved",
    ):
        return SAVE, "policy_enforced"
    try:
        data = decode(text.encode())
    except (ValueError, RecursionError):
        raise protocol() from None
    if not isinstance(data, dict) or set(data) != {"action"}:
        raise protocol()
    action = data["action"]
    if valid and action in (EXTRACT, "stop", "finish", "end_turn"):
        return SAVE, "policy_enforced"
    if action != (SAVE if valid else EXTRACT):
        raise protocol()
    return action, "model_selected"


class Router(Model):
    def __init__(self, op):
        self.op = op
        self.pending = None
        self.cycles = 0

    def get_config(self):
        return {"model_id": "chat-fast"}

    def update_config(self, **kwargs):
        raise NotImplementedError()

    def structured_output(self, *args, **kwargs):
        raise NotImplementedError()

    def latest(self, messages):
        if self.pending is None:
            if self.op.state != "READY":
                raise protocol()
            return self.op.control()
        try:
            (block,) = messages[-1]["content"]
            result = block["toolResult"]
            (item,) = result["content"]
            value = decode(item["text"].encode())
            if (
                result["toolUseId"] != self.pending["toolUseId"]
                or result["status"] != "success"
                or value != self.op.control()
            ):
                raise ValueError()
            return value
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            raise protocol() from None

    async def choose(self, specs, control):
        text = await self.op.request(
            routing=True,
            context=json.dumps(
                {"tools": specs, "latest": control}, separators=(",", ":")
            ),
            schema=ACTION_SCHEMA,
        )
        return proposal(text, control["status"] == "VALID")

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        op = self.op
        self.cycles += 1
        if (
            self.cycles > op.limit + 2
            or system_prompt != AGENT_PROMPT_V1
            or sorted(s["name"] for s in tool_specs or []) != [EXTRACT, SAVE]
        ):
            raise protocol()
        control = self.latest(messages)
        yield {"messageStart": {"role": "assistant"}}
        if op.state in TERMINAL:
            yield {"contentBlockStart": {"start": {}}}
            yield {"contentBlockDelta": {"delta": {"text": "END"}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}
            return
        if self.cycles > op.limit + 1:
            raise protocol()
        try:
            action, source = await self.choose(tool_specs, control)
        except (Failure, TimeoutError) as exc:
            # A later SDK cycle may wrap provider exceptions. Keep only the public error.
            op.fail(
                exc if isinstance(exc, Failure) else Failure(504, "gateway_timeout")
            )
            raise
        op.guard(action)
        op.ids.source = source
        use = {"name": action, "toolUseId": str(uuid4())}
        self.pending = {**use, "input": {}}
        yield {"contentBlockStart": {"start": {"toolUse": use}}}
        yield {"contentBlockDelta": {"delta": {"toolUse": {"input": "{}"}}}}
        yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "tool_use"}}


class Simulation(Router):
    async def choose(self, specs, control):
        return (SAVE if control["status"] == "VALID" else EXTRACT), "scripted"


def create_agent(op, router):
    @tool
    async def metadata_extraction() -> dict:
        """Extract the current note once. Use first or after RETRYABLE_INVALID. Returns validation status and safe codes. Never writes to the database."""
        return await op.extract_once()

    @tool
    async def save_result() -> dict:
        """Persist the current validated snapshot immediately after VALID. Takes no data. Never call before VALID or after a terminal status."""
        return await op.persist_validated_snapshot()

    agent = Agent(
        model=router,
        tools=[metadata_extraction, save_result],
        system_prompt=AGENT_PROMPT_V1,
        tool_executor=SequentialToolExecutor(),
        callback_handler=None,
        retry_strategy=None,
        session_manager=None,
        context_manager=False,
    )

    def before(event):
        blocks = event.agent.messages[-1]["content"]
        use = event.tool_use
        if (
            len(blocks) != 1
            or blocks[0].get("toolUse") != use
            or use != router.pending
            or use["input"] != {}
            or not event.selected_tool
        ):
            event.cancel_tool = True
            op.fail(protocol())
            return
        op.guard(use["name"])
        op.events.append(("before", use["name"], use["toolUseId"]))

    def after(event):
        op.events.append(("after", event.tool_use["name"], event.tool_use["toolUseId"]))

    agent.hooks.add_callback(BeforeToolCallEvent, before)
    agent.hooks.add_callback(AfterToolCallEvent, after)
    return agent


async def run(op, factory=None):
    router = (factory or (Simulation if op.cfg.simulated else Router))(op)
    agent = create_agent(op, router)
    try:
        await agent.invoke_async("Begin.")
    except Failure:
        raise
    except Exception:
        raise op.failure or protocol() from None
    if op.failure:
        raise op.failure
    if op.state not in ("SAVED", "ALREADY_SAVED") or not op.stored:
        raise protocol()
    return op.stored
