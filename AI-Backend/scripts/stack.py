"""Isolated HTTP exercise. Only synthetic inputs are allowed for live inference."""

import json
import os
import secrets
import select
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import jsonschema
from pytest_socket import socket_allow_hosts

from clinical.api import PATH
from clinical.config import Settings
from clinical.extraction import CLINICAL_NOTE_SCHEMA, payload
from clinical.models import ClinicalNoteResult
from clinical.protocol import Correlation


def receive(proc):
    if not select.select([proc.stdout], [], [], 240)[0]:
        raise TimeoutError("lab startup")
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError("lab unavailable")
    return json.loads(line)


def query(proc, data):
    proc.stdin.write(data + "\n")
    proc.stdin.flush()
    return receive(proc)


@contextmanager
def lab(mode, key):
    proc = subprocess.Popen(
        ["sh", "scripts/lab.sh", mode],
        cwd="../local-llm-gateway",
        env={"LAB_KEY": key, "PATH": os.environ["PATH"], "HOME": os.environ["HOME"]},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        yield proc, receive(proc)["url"]
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=10)


@contextmanager
def backend(mode, url, key, caller):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        env = dict(
            PYTHONPATH="src",
            PATH=os.environ["PATH"],
            AI_BACKEND_API_KEY=caller,
            LLM_GATEWAY_API_KEY=key,
            LLM_GATEWAY_BASE_URL=url,
            LLM_EXPECTED_GATEWAY_MODE=mode,
        )
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                f"""from pytest_socket import socket_allow_hosts
socket_allow_hosts(['127.0.0.1','::1'],allow_unix_socket=True)
import uvicorn
uvicorn.run('clinical.api:create',factory=True,fd={s.fileno()},access_log=False,log_level='error')
""",
            ],
            pass_fds=[s.fileno()],
            env=env,
        )
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}",
                trust_env=False,
                timeout=60,
                headers={"Authorization": "Bearer " + caller},
            ) as http:
                end = time.monotonic() + 45
                while True:
                    try:
                        if http.get("/health/readiness", timeout=6).status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    if time.monotonic() >= end:
                        raise RuntimeError("not ready")
                    time.sleep(0.2)
                yield http
        finally:
            proc.terminate()
            proc.wait(timeout=15)


def routing(proc, notes):
    cfg = Settings(_env_file=None, llm_expected_gateway_mode="ollama")
    for limit in (256, 512):
        for n, note in enumerate(notes, 1):
            data = payload(cfg, note["text"], Correlation.fresh(), 50) | dict(
                max_tokens=limit
            )
            result = query(
                proc, json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            )
            print("route", limit, n, result)
            assert result["route"] == "small" and result["budget"] <= 4096
    data = payload(cfg, "abc " * 5000, Correlation.fresh(), 50)
    assert query(proc, json.dumps(data))["route"] == "context_length_exceeded"


def audit(gw, res):
    deadline = time.monotonic() + 10
    while True:
        rows = (
            gw.get("/usage", params={"trace": res.headers["x-trace-id"]})
            .raise_for_status()
            .json()["data"]
        )
        if rows:
            break
        if time.monotonic() > deadline:
            raise TimeoutError("audit")
        time.sleep(0.1)
    assert (
        len(rows) == 1 and rows[0]["client_request_id"] == res.headers["x-request-id"]
    )
    return gw.get("/requests/" + rows[0]["request_id"]).raise_for_status().json()


def main(mode):
    socket_allow_hosts(["127.0.0.1", "::1"], allow_unix_socket=True)
    assert mode in ("offline", "ollama")
    notes = json.loads(Path("tests/synthetic.json").read_text())
    if mode == "offline" and len(sys.argv) > 2:
        notes = json.load(sys.stdin)
    assert len(notes) == 5
    key, caller = secrets.token_hex(24), secrets.token_hex(24)
    seen = set()
    with (
        lab(mode, key) as (proc, url),
        httpx.Client(
            base_url=url,
            headers={"Authorization": "Bearer " + key},
            trust_env=False,
            timeout=12,
        ) as gw,
    ):
        assert gw.get(url[:-3] + "/health").json()["mode"] == mode
        if mode == "offline":
            routing(proc, notes)
        with backend(mode, url, key, caller) as http:
            for n, note in enumerate(notes, 1):
                start = time.monotonic()
                res = http.post(PATH, json=note)
                elapsed = time.monotonic() - start
                info = audit(gw, res)
                print(
                    "row",
                    n,
                    "http",
                    res.status_code,
                    "seconds",
                    round(elapsed, 3),
                    "attempts",
                    len(info["attempts"]),
                    "model",
                    info["model"],
                    "simulated",
                    info["simulated"],
                    "error",
                    info["error"],
                    flush=True,
                )
                if res.status_code != 200:
                    raise RuntimeError("extraction failed")
                assert res.headers["x-simulated"] == str(
                    mode == "offline"
                ).lower() and info["simulated"] == (mode == "offline")
                assert (
                    info["request_id"] == res.headers["x-gateway-request-id"]
                    and info["request_id"] not in seen
                )
                assert info["status"] == "success" and len(info["attempts"]) == 1
                if mode == "ollama":
                    assert info["model"] == "gemma3:4b"
                seen.add(info["request_id"])
                assert (
                    note["text"] not in json.dumps(info, ensure_ascii=False)
                    and note["id"] not in json.dumps(info)
                    and "medications" not in json.dumps(info)
                )
                ClinicalNoteResult.model_validate(res.json())
                jsonschema.Draft202012Validator(CLINICAL_NOTE_SCHEMA).validate(
                    res.json()
                )
                assert elapsed < 55
                print("schema valid", n)
            stats = query(proc, "stats")
            assert stats["gateway"] == len(seen) == 5 and not stats["lost"]
            if mode == "offline":
                assert stats["provider"] == 5
            print("verified", stats if mode == "offline" else "live transport")


if __name__ == "__main__":
    main(sys.argv[1])
