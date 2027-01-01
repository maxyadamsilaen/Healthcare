"""Start only the owned backend process. No shell expansion of dotenv values."""

import os
import secrets
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values

run = Path(".run")
port = int(os.getenv("BACKEND_PORT", "8001"))
pid = run / ("backend.pid" if port == 8001 else f"backend-{port}.pid")
env = Path(".env")


def bootstrap():
    if not env.exists():
        with open(env, "x", opener=lambda p, f: os.open(p, f, 0o600)) as out:
            out.write("AI_BACKEND_API_KEY=" + secrets.token_hex(32) + "\n")
    if not dotenv_values(env, interpolate=False).get("AI_BACKEND_API_KEY"):
        raise SystemExit("AI_BACKEND_API_KEY kosong. Periksa .env.")
    env.chmod(0o600)


def start():
    from results import runtime

    bootstrap()
    cfg = dotenv_values(env, interpolate=False)
    gateway = os.getenv("LLM_GATEWAY_API_KEY") or cfg.get("LLM_GATEWAY_API_KEY")
    if not gateway:
        raise SystemExit("Set LLM_GATEWAY_API_KEY to the internal client credential")
    run.mkdir(exist_ok=True, mode=0o700)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))
    child_env = {
        k: v
        for k, v in os.environ.items()
        if k
        in (
            "PATH",
            "HOME",
            "REQUEST_DEADLINE_SECONDS",
            "EXTRACTION_MAX_ATTEMPTS",
            "MAX_CONCURRENT_EXTRACTIONS",
            "AI_BACKEND_API_KEY",
        )
        or k.startswith("LLM_")
    }
    mode = child_env.get("LLM_EXPECTED_GATEWAY_MODE") or cfg.get(
        "LLM_EXPECTED_GATEWAY_MODE", "gemini"
    )
    if (
        mode not in ("gemini", "openai")
        or child_env.get(
            "LLM_REQUIRE_LOCAL_PROCESSING",
            cfg.get("LLM_REQUIRE_LOCAL_PROCESSING", "false"),
        ).lower()
        != "false"
    ):
        raise SystemExit(
            "Migrate LLM_EXPECTED_GATEWAY_MODE and remove local-only flags before cloud use"
        )
    child_env.update(runtime(mode))
    child_env.update(PYTHONPATH="src", LLM_GATEWAY_API_KEY=gateway)
    with pid.with_suffix(".log").open("a") as log:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "clinical.api:create",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--workers",
                "1",
                "--no-access-log",
                "--log-level",
                "warning",
            ],
            env=child_env,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    pid.write_text(str(proc.pid))
    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=6
    ) as http:
        for _ in range(120):
            if proc.poll() is not None:
                break
            try:
                if http.get("/health").is_success:
                    status = http.get("/health/readiness").status_code
                    print(f"http://127.0.0.1:{port}/docs readiness", status)
                    if status != 200:
                        raise SystemExit(
                            "Backend aktif, periksa mode dan readiness Gateway"
                        )
                    return
            except httpx.TransportError:
                pass
            time.sleep(0.5)
    raise SystemExit("Backend belum aktif")


def stop():
    if not pid.exists():
        return
    number = int(pid.read_text())
    cmd = subprocess.run(
        ["ps", "-p", str(number), "-o", "command="], capture_output=True, text=True
    ).stdout
    if cmd:
        if (
            str(Path.cwd() / ".venv/bin/python") not in cmd
            or "uvicorn clinical.api:create" not in cmd
            or f"--port {port}" not in cmd
        ):
            raise SystemExit("PID tidak cocok")
        os.kill(number, signal.SIGTERM)
        for _ in range(100):
            try:
                os.kill(number, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            raise SystemExit("Shutdown belum selesai")
    pid.unlink()


def doctor():
    print(sys.version.split()[0])
    for service_port in (8000, port, int(os.getenv("RESULTS_PORT", "55434"))):
        with socket.socket() as sock:
            print(
                service_port,
                "listening"
                if not sock.connect_ex(("127.0.0.1", service_port))
                else "free",
            )


{"up": start, "down": stop, "bootstrap": bootstrap, "doctor": doctor}[sys.argv[1]]()
