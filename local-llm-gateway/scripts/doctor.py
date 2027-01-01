"""Resolve the active vendor in Gateway only. No inference in doctor."""

import os
import sys
from io import StringIO
from pathlib import Path

from dotenv import dotenv_values


def configure():
    lines = Path(".env").read_text().splitlines() if Path(".env").exists() else []
    file = dotenv_values(
        stream=StringIO("\n".join(line for line in lines if "_API_KEY" not in line)),
        interpolate=False,
    )
    mode = os.environ.get("LLM_PROVIDER", file.get("LLM_PROVIDER", "gemini"))
    if mode not in ("gemini", "openai"):
        raise SystemExit("Migrate LLM_PROVIDER to gemini or openai")
    os.environ["LLM_PROVIDER"] = mode
    name = mode.upper() + "_API_KEY"
    file.update(
        dotenv_values(
            stream=StringIO(
                "\n".join(line for line in lines if line.strip().startswith(name + "="))
            ),
            interpolate=False,
        )
    )
    for k in (
        "MODE",
        "PROFILE",
        "ALLOW_CLOUD",
        "ISOLATED_LAB",
        "GROQ_FREE_CONFIRMED",
        "LLM_REQUIRE_LOCAL_PROCESSING",
    ):
        if file.get(k) and (
            k != "LLM_REQUIRE_LOCAL_PROCESSING" or file[k].lower() != "false"
        ):
            raise SystemExit(
                "Remove legacy or local-only configuration before migration"
            )
    for k in (
        "CLIENT_A_KEY",
        "CLIENT_B_KEY",
        mode.upper() + "_MODEL",
        mode.upper() + "_API_KEY",
        "GEMINI_FREE_TIER_CONFIRMED",
        "OPENAI_ENABLED",
    ):
        if k not in os.environ and file.get(k):
            os.environ[k] = file[k]
    for k in list(os.environ):
        if (
            k.startswith("OPENAI_")
            and k != "OPENAI_ENABLED"
            and not (mode == "openai" and k in ("OPENAI_API_KEY", "OPENAI_MODEL"))
        ) or (mode == "openai" and k.startswith("GEMINI_")):
            del os.environ[k]
    return file


def doctor():
    from gateway.infrastructure.settings import Settings

    cfg = Settings()
    if "smoke" in sys.argv and (
        cfg.mode != "gemini" or os.getenv("OPENAI_ENABLED", "false").lower() != "false"
    ):
        raise SystemExit("Gemini smoke requires Gemini only")
    cfg.load()
    print("cloud", cfg.mode, cfg.model, cfg.problem or "configured", "access untested")
    if cfg.problem:
        raise SystemExit(1)


if __name__ == "__main__":
    values = configure()
    if "serve" in sys.argv:
        import uvicorn

        os.environ.setdefault(
            "DATABASE_URL",
            f"postgres://gateway_runtime:{values.get('RUNTIME_PASSWORD', '')}@127.0.0.1:55432/gateway_demo?sslmode=disable",
        )
        uvicorn.run(
            "gateway.interface.api:create",
            factory=True,
            host="0.0.0.0" if "container" in sys.argv else "127.0.0.1",
            port=int(os.getenv("GATEWAY_PORT", 8000)),
            access_log=False,
            log_level="warning",
        )
    else:
        doctor()
