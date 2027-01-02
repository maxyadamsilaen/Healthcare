import json
from typing import Annotated, Literal, Self

from jsonschema import Draft202012Validator, SchemaError
from pydantic import BaseModel, ConfigDict, Field, model_validator

Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.:-]{1,80}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


def schema(value):
    try:
        Draft202012Validator.check_schema(value)
    except SchemaError:
        raise ValueError("invalid schema") from None
    if value.get("type") != "object":
        raise ValueError()


class Function(Strict):
    name: Name
    description: str | None = Field(default=None, max_length=4096)
    parameters: dict
    strict: bool | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        schema(self.parameters)
        return self


class Tool(Strict):
    type: Literal["function"]
    function: Function


class CallData(Strict):
    name: Name
    arguments: str


class Call(Strict):
    id: Name
    type: Literal["function"]
    function: CallData


class Message(Strict):
    role: Literal["user", "system", "assistant", "tool"]
    content: str | None = None
    tool_call_id: Name | None = None
    tool_calls: list[Call] | None = Field(None, min_length=1, max_length=32)

    @model_validator(mode="after")
    def check(self) -> Self:
        if (
            (self.role == "tool") != (self.tool_call_id is not None)
            or (self.tool_calls and self.role != "assistant")
            or (not self.tool_calls and not self.content)
        ):
            raise ValueError()
        return self


class Selection(Strict):
    name: Name


class Choice(Strict):
    type: Literal["function"]
    function: Selection


class Structure(Strict):
    name: Name
    definition: dict = Field(alias="schema")
    strict: bool | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        schema(self.definition)
        return self


class Format(Strict):
    type: Literal["json_object", "json_schema"]
    json_schema: Structure | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        if (self.type == "json_schema") != bool(self.json_schema):
            raise ValueError()
        return self


class Stream(Strict):
    include_usage: bool = False


class Options(Strict):
    expected_provider: Name | None = None
    expected_model: Name | None = None
    client_trace_id: Name | None = None
    client_request_id: Name | None = None
    caller_app: Name | None = None
    caller_feature: Name | None = None
    labels: dict[Name, Name] = Field(default_factory=dict, max_length=8)
    fallback_strategy: Literal["auto", "specified", "none"] = "none"
    fallback_models: list[Name] = Field(default_factory=list, max_length=3)
    require_local_processing: bool = False
    retry: int = Field(0, ge=0, le=1)
    timeout_ms: int | None = Field(None, gt=0, le=600000)


class Request(Strict):
    model: Name
    messages: list[Message] = Field(min_length=1, max_length=128)
    tools: list[Tool] | None = Field(None, min_length=1, max_length=32)
    tool_choice: Choice | Literal["none", "auto", "required"] | None = None
    stream: bool = False
    stream_options: Stream | None = None
    temperature: float | None = Field(None, ge=0, le=2)
    max_tokens: int | None = Field(None, gt=0, le=32768)
    response_format: Format | None = None
    gateway_options: Options = Field(default_factory=Options)

    @model_validator(mode="after")
    def check(self) -> Self:
        o = self.gateway_options
        names = [self.model, *o.fallback_models]
        functions = [t.function.name for t in self.tools or []]
        if (
            len(set(names)) != len(names)
            or (o.fallback_strategy == "specified") != bool(o.fallback_models)
            or (self.stream_options and not self.stream)
            or (self.tool_choice and not functions)
            or len(set(functions)) != len(functions)
            or (
                isinstance(self.tool_choice, Choice)
                and self.tool_choice.function.name not in functions
            )
        ):
            raise ValueError()
        return self

    def payload(self):
        body = self.model_dump(
            by_alias=True, exclude={"model", "gateway_options"}, exclude_none=True
        )
        for m in body["messages"]:
            m.setdefault("content", None)
        return body

    def needs(self):
        features = set()
        if self.stream:
            features.add("stream")
        if self.tools or any(m.tool_calls or m.role == "tool" for m in self.messages):
            features.add("tools")
        if self.response_format:
            features.add(self.response_format.type)
        return features

    def input_material(self):
        payload = self.payload()
        return json.dumps(
            {
                k: payload[k]
                for k in ("messages", "tools", "tool_choice", "response_format")
                if k in payload
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )


def estimate_input(target, request, material):
    """Local approximation, deliberately independent of HTTP serialization."""
    return (len(material.encode()) + 2) // 3 + 8 * len(request.messages) + 8


def token_budget(target, request, material, counter=estimate_input):
    inputs = counter(target, request, material)
    return inputs + (inputs + 9) // 10 + 32 + (request.max_tokens or 256)


class Fault(Exception):
    def __init__(self, status: int, code: str, delay: float = 0):
        self.status, self.code, self.delay = status, code, delay
        super().__init__(code)

    def body(self, rid):
        return {
            "error": dict(
                message=self.code.replace("_", " "),
                code=self.code,
                type="gateway_error",
                param=None,
                request_id=rid,
            )
        }
