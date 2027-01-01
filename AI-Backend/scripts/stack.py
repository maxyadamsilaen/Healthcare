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
from quality import assess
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
            "LAB_TEST_PORT": os.getenv("LAB_TEST_PORT", "55441"),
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
    entries = []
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
        entries.append(
            {
                k: info[k]
                for k in (
                    "request_id",
                    "feature",
                    "status",
                    "model",
                    "deployment",
                    "simulated",
                    "duration",
                    "inputs",
                    "outputs",
                    "error",
                )
            }
            | {"provider_ms": attempt["duration"]}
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
        )

    return entries


def main(mode, deadline=None, evidence=None):
    socket_allow_hosts(["127.0.0.1", "::1"], allow_unix_socket=True)
    assert mode in ("offline", "ollama")
    if mode == "ollama":
        assess([], "live")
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
            records = []
            directory = Path("reports")
            directory.mkdir(exist_ok=True)
            path = directory / f"stack-{mode}.json"
            keys = []
            values = []
            for n, note in enumerate(notes, 1):
                if deadline is not None and time.monotonic() + 60 > deadline:
                    raise SystemExit("experiment budget")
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
                        mode,
                        [key_id],
                        res.text if res.status_code == 200 else None,
                        caller=caller,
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
                stats = query(proc, "stats")
                arrived = stats["gateway"] - len(seen)
                started = int(res.headers["x-agent-model-calls"]) + int(
                    res.headers["x-extraction-attempts"]
                )
                records.append(
                    dict(
                        case=n,
                        trace=res.headers["x-trace-id"],
                        request=res.headers["x-request-id"],
                        http=res.status_code,
                        client_ms=round(elapsed * 1000, 3),
                        server_timing=res.headers["server-timing"],
                        sources=res.headers["x-action-sources"],
                        started=started,
                        routing=int(res.headers["x-agent-model-calls"]),
                        extraction=int(res.headers["x-extraction-attempts"]),
                        save=int(res.headers["x-save-calls"]),
                        received=arrived,
                        audit_lost=stats["lost"],
                        rows=len(rows),
                    )
                )
                path.write_text(json.dumps(records, indent=2))
                if started != arrived:
                    raise SystemExit(
                        "POST did not reach lab"
                        if arrived < started
                        else "unexpected POST"
                    )
                entries = audit(gw, res, seen, mode, note)
                timings = query(proc, "timings")
                for info in entries:
                    info.update(timings.get(info["request_id"], {}))
                    assert info["wire_requests"] == 1
                records[-1]["gateway"] = entries
                path.write_text(json.dumps(records, indent=2))
                assert stats["lost"] == 0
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
                        and res.headers["x-agent-model-calls"] == "0"
                    )
                assert res.headers["x-action-source"] == "policy_enforced"
                assert (
                    int(res.headers["x-operation-attempts-used"])
                    == row["attempt_count"]
                )
                assert res.headers["x-action-sources"].split(",") == [
                    "scripted" if mode == "offline" else "model_selected"
                ] * row["attempt_count"] + ["policy_enforced"]
                ClinicalNoteResult.model_validate(res.json())
                jsonschema.Draft202012Validator(CLINICAL_NOTE_SCHEMA).validate(
                    res.json()
                )
                values.append(res.json())
                assert elapsed < 55
                replay = http.post(
                    PATH, json=note, headers={"Idempotency-Key": str(key_id)}
                )
                assert replay.status_code == 200 and replay.json() == res.json()
                assert replay.headers["x-save-status"] == "already_saved"
                assert all(
                    replay.headers[k] == "0"
                    for k in (
                        "x-extraction-attempts",
                        "x-save-calls",
                        "x-agent-model-calls",
                    )
                )
                assert all(
                    replay.headers[k] == res.headers[k]
                    for k in (
                        "x-result-id",
                        "x-gateway-request-id",
                        "x-operation-attempts-used",
                    )
                )
                assert query(proc, "stats") == stats
                if mode == "ollama" and n < len(notes):
                    assess(values, "live")
                records[-1]["replay"] = True
                path.write_text(json.dumps(records, indent=2))
            stats = query(proc, "stats")
            assert stats["gateway"] == len(seen) and not stats["lost"]
            if mode == "offline":
                assert stats["provider"] == 7 == len(seen)
            saved = asyncio.run(inspect_rows(mode, keys, caller=caller))
            assert len(saved) == len({row["result_id"] for row in saved}) == 5
            if evidence is not None:
                evidence["stack"] = "PASS"
            print("technical PASS", mode, stats, "rows", 5, "replays", 5)
            if mode == "ollama":
                if assess(values, "live")["status"] != "PASS":
                    raise SystemExit("quality failed or incomplete")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception:
        raise SystemExit("stack inspection failed") from None
