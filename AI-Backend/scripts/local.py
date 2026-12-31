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
pid = run / "backend.pid"
env = Path(".env")


def bootstrap():
    if not env.exists():
        with open(env, "x", opener=lambda p, f: os.open(p, f, 0o600)) as out:
            out.write("AI_BACKEND_API_KEY=" + secrets.token_hex(32) + "\n")
    if not dotenv_values(env, interpolate=False).get("AI_BACKEND_API_KEY"):
        raise SystemExit("AI_BACKEND_API_KEY kosong. Periksa .env.")
    env.chmod(0o600)


def start():
    bootstrap()
    cfg = dotenv_values(env, interpolate=False)
    gateway = os.getenv("LLM_GATEWAY_API_KEY") or cfg.get("LLM_GATEWAY_API_KEY")
    if not gateway:
        with open("../local-llm-gateway/.env") as src:
            gateway = next(
                (
                    line.partition("=")[2].strip()
                    for line in src
                    if line.startswith("CLIENT_A_KEY=")
                ),
                None,
            )
    if not gateway:
        raise SystemExit("Missing Gateway key")
    run.mkdir(exist_ok=True, mode=0o700)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 8001))
    child_env = {
        k: v
        for k, v in os.environ.items()
        if k
        in (
            "PATH",
            "HOME",
            "REQUEST_DEADLINE_SECONDS",
            "MAX_CONCURRENT_EXTRACTIONS",
            "AI_BACKEND_API_KEY",
        )
        or k.startswith("LLM_")
    }
    child_env.update(PYTHONPATH="src", LLM_GATEWAY_API_KEY=gateway)
    with (run / "backend.log").open("a") as log:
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
                "8001",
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
        base_url="http://127.0.0.1:8001", trust_env=False, timeout=6
    ) as http:
        for _ in range(120):
            if proc.poll() is not None:
                break
            try:
                if http.get("/health").is_success:
                    status = http.get("/health/readiness").status_code
                    print("http://127.0.0.1:8001/docs readiness", status)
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
            or "--port 8001" not in cmd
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
    for port in (8000, 8001, 11434):
        with socket.socket() as sock:
            print(
                port,
                "listening" if not sock.connect_ex(("127.0.0.1", port)) else "free",
            )


{"up": start, "down": stop, "bootstrap": bootstrap, "doctor": doctor}[sys.argv[1]]()
