import os
import re
from pathlib import Path

import yaml
from pydantic import TypeAdapter

from gateway.domain.policy import MODELS, Client, Registry, Target, validate


class Settings:
    """Only the selected credential is resolved. No vendor discovery."""

    def __init__(self):
        if any(
            os.getenv(k)
            for k in (
                "MODE",
                "PROFILE",
                "ALLOW_CLOUD",
                "ISOLATED_LAB",
                "GROQ_FREE_CONFIRMED",
            )
        ):
            raise ValueError(
                "Legacy configuration. Remove legacy flags and set LLM_PROVIDER explicitly"
            )
        self.mode = os.getenv("LLM_PROVIDER", "gemini")
        if self.mode not in MODELS:
            raise ValueError("Migrate LLM_PROVIDER to gemini or openai")
        self.model = MODELS[self.mode]
        if os.getenv(self.mode.upper() + "_MODEL", self.model) != self.model:
            raise ValueError("Unapproved model")
        if os.getenv("LLM_REQUIRE_LOCAL_PROCESSING", "false").lower() != "false":
            raise ValueError("Cloud processing prohibited")
        self.problem: str | None = None

    def load(self):
        name = self.mode.upper() + "_API_KEY"
        target = Target(
            id=self.mode,
            provider=self.mode,
            model=self.model,
            credential=name,
            caps=["stream", "tools", "json_schema", "json_object"],
        )
        reg = Registry(
            version="cloud1",
            aliases={
                alias: [self.mode] for alias in ("chat-fast", "chat-auto", "chat-smart")
            },
            targets=[target],
        )
        clients = TypeAdapter(list[Client]).validate_python(
            yaml.safe_load(
                (
                    Path(__file__).resolve().parents[3] / "config/clients.example.yaml"
                ).read_text()
            )
        )
        keys = validate(reg, clients, os.environ, self.mode)
        switch = (
            "GEMINI_FREE_TIER_CONFIRMED" if self.mode == "gemini" else "OPENAI_ENABLED"
        )
        key = os.getenv(name, "")
        self.problem = None
        if os.getenv(switch, "false").lower() != "true":
            self.problem = (
                "free_tier_unconfirmed"
                if self.mode == "gemini"
                else "provider_disabled"
            )
        elif (
            not re.fullmatch(r"[!-~]+", key)
            or key in keys
            or (self.mode == "openai") != key.startswith("sk-")
        ):
            self.problem = "missing_or_invalid_active_key"
        return reg, keys, {} if self.problem else {name: key}
