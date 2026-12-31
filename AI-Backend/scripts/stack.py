"""Isolated HTTP exercise. Only synthetic inputs are allowed for live inference."""

import asyncio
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
from uuid import UUID, uuid4

import httpx
import jsonschema
from pytest_socket import socket_allow_hosts
from results import inspect_rows, runtime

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
        env={
            "LAB_TEST_PORT": os.getenv("LAB_TEST_PORT", "55433"),
            "LAB_KEY": key,
            "PATH": os.environ["PATH"],
            "HOME": os.environ["HOME"],
        },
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
            **runtime(mode),
            EXTRACTION_MAX_ATTEMPTS="10",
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


def audit(gw, res, seen, mode, note):
    trace = res.headers["x-trace-id"]
    extraction = int(res.headers["x-extraction-attempts"])
    decisions = int(res.headers["x-agent-model-calls"])
    deadline = time.monotonic() + 10
    while True:
        rows = (
            gw.get("/usage", params={"trace": trace, "limit": 100})
            .raise_for_status()
            .json()["data"]
        )
        if len(rows) >= extraction + decisions:
            break
        if time.monotonic() >= deadline:
            raise TimeoutError("audit")
        time.sleep(0.1)
    assert len(rows) == extraction + decisions
    features = []
    final = None
    for row in reversed(rows):
        rid = str(UUID(row["request_id"]))
        assert rid not in seen
        seen.add(rid)
        info = gw.get("/requests/" + rid).raise_for_status().json()
        assert (
            info["trace"] == trace
            and info["client_request_id"] == res.headers["x-request-id"]
        )
        assert (
            info["app"] == "ai-backend"
            and info["alias"] == "chat-fast"
            and info["mode"] == mode
        )
        assert info["simulated"] == (mode == "offline")
        assert (info["model"], info["deployment"]) in (
            (("synthetic-small", "a"), ("synthetic-small", "b"))
            if mode == "offline"
            else (("gemma3:4b", "small"),)
        )
        (attempt,) = info["attempts"]
        assert (
            attempt["request_id"] == rid
            and attempt["kind"] == "initial"
            and attempt["ordinal"] == 1
        )
        assert (
            attempt["deployment"] == info["deployment"]
            and attempt["model"] == info["model"]
        )
        assert (
            info["duration"] >= 0
            and attempt["duration"] >= 0
            and info["status"] == attempt["status"]
        )
        assert (
            info["status"] == "success"
            or res.status_code != 200
            and info["status"] in ("failed", "cancelled")
        )
        assert not any(
            v in json.dumps(info, ensure_ascii=False)
            for v in (
                note["text"],
                note["id"],
                "medications",
                "SENTINEL",
                "You coordinate",
                "You extract",
            )
        )
        features.append(info["feature"])
        if info["feature"] == "metadata_extraction":
            final = rid
        print(
            "audit",
            info["feature"],
            info["model"],
            info["deployment"],
            info["simulated"],
            info["status"],
            info["error"],
            info["duration"],
            "ms",
        )
    assert (
        features.count("metadata_extraction") == extraction
        and features.count("agent_routing") == decisions
    )
    if res.status_code == 200:
        assert res.headers["x-gateway-request-id"] == final
        assert features == (
            ["metadata_extraction"] * extraction
            if mode == "offline"
            else ["agent_routing", "metadata_extraction"] * extraction
            + ["agent_routing"]
        )


def main(mode):
    socket_allow_hosts(["127.0.0.1", "::1"], allow_unix_socket=True)
    assert mode in ("offline", "ollama")
    notes = json.loads(Path("tests/synthetic.json").read_text())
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
            keys = []
            values = []
            for n, note in enumerate(notes, 1):
                if n == 3 and mode == "offline":
                    assert query(proc, "truncate-twice") == {"queued": 2}
                key_id = uuid4()
                keys.append(key_id)
                start = time.monotonic()
                res = http.post(
                    PATH, json=note, headers={"Idempotency-Key": str(key_id)}
                )
                elapsed = time.monotonic() - start
                rows = asyncio.run(
                    inspect_rows(
                        mode, [key_id], res.text if res.status_code == 200 else None
                    )
                )
                print(
                    "row",
                    n,
                    "http",
                    res.status_code,
                    "seconds",
                    round(elapsed, 3),
                    "rows",
                    len(rows),
                    *[
                        res.headers.get(k)
                        for k in (
                            "x-agent-model-calls",
                            "x-extraction-attempts",
                            "x-save-calls",
                            "x-action-source",
                            "server-timing",
                        )
                    ],
                    flush=True,
                )
                audit(gw, res, seen, mode, note)
                if res.status_code != 200:
                    print(
                        "error",
                        res.json()["error"]["code"],
                        "stats",
                        query(proc, "stats"),
                    )
                    assert not rows
                    raise SystemExit("Stopping after first failure")
                assert (
                    res.headers["x-save-status"] == "saved"
                    and res.headers["x-save-calls"] == "1"
                )
                (row,) = rows
                assert row["matches"] is True
                assert row["result_id"] == UUID(res.headers["x-result-id"]) and row[
                    "gateway_request_id"
                ] == UUID(res.headers["x-gateway-request-id"])
                assert (
                    row["simulated"] == (mode == "offline")
                    and res.headers["x-simulated"] == str(row["simulated"]).lower()
                )
                assert row["attempt_count"] == int(res.headers["x-extraction-attempts"])
                if mode == "offline":
                    assert (
                        row["attempt_count"] == (3 if n == 3 else 1)
                        and res.headers["x-action-source"] == "scripted"
                    )
                ClinicalNoteResult.model_validate(res.json())
                jsonschema.Draft202012Validator(CLINICAL_NOTE_SCHEMA).validate(
                    res.json()
                )
                values.append(res.json())
                assert elapsed < 55
            stats = query(proc, "stats")
            assert stats["gateway"] == len(seen) and not stats["lost"]
            if mode == "offline":
                assert stats["provider"] == 7 == len(seen)
            else:
                from quality import evaluate

                print("fact checks", evaluate(values))
            assert len(asyncio.run(inspect_rows(mode, keys))) == 5
            print("verified", stats, "rows", 5)


if __name__ == "__main__":
    main(sys.argv[1])
