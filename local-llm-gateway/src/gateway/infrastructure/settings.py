import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import TypeAdapter
from pydantic_settings import BaseSettings

from gateway.domain.policy import Client, Registry, validate


class Settings(BaseSettings):
    mode: Literal["offline", "ollama", "cloud_free"] = "offline"
    config_dir: Path = Path("config")
    allow_cloud: bool = False
    groq_free_confirmed: bool = False
    container: bool = False

    def load(self):
        def read(name):
            return yaml.safe_load((self.config_dir / name).read_text())

        reg = Registry.model_validate(
            read(
                "models."
                + self.mode
                + (".example" if self.mode == "cloud_free" else "")
                + ".yaml"
            )
        )
        clients = TypeAdapter(list[Client]).validate_python(
            read("clients.example.yaml")
        )
        keys = validate(
            reg,
            clients,
            os.environ,
            self.mode,
            self.allow_cloud,
            self.groq_free_confirmed,
        )
        secrets = {
            t.credential: os.environ[t.credential] if not t.local else t.credential
            for t in reg.targets
        }
        return reg, keys, secrets

    def urls(self):
        urls = dict(
            fixture="http://fixture:8111/v1"
            if self.container
            else "http://127.0.0.1:8111/v1",
            host="http://host.docker.internal:11434/v1"
            if self.container
            else "http://127.0.0.1:11434/v1",
            groq="https://api.groq.com/openai/v1",
            openrouter="https://openrouter.ai/api/v1",
        )

        return {
            key: url
            for key, url in urls.items()
            if key
            in {
                "offline": ("fixture",),
                "ollama": ("host",),
                "cloud_free": ("groq", "openrouter"),
            }[self.mode]
        }
