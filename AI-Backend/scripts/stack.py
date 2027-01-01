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
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import benchmark
import httpx
import jsonschema
from pytest_socket import socket_allow_hosts
from quality import assess, boolean_control
from results import inspect_rows, runtime

from clinical.api import PATH
from clinical.config import MODELS, Settings
from clinical.demo import permitted
from clinical.extraction import CLINICAL_NOTE_SCHEMA
from clinical.models import ClinicalNoteIn, ClinicalNoteResult
from clinical.protocol import decode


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
            "LAB_TEST_PORT": os.getenv("LAB_TEST_PORT", "55452"),
            "LAB_KEY": key,
            **(
                {
                    k: os.environ[k]
                    for k in (
                        "LLM_PROVIDER",
                        "GEMINI_API_KEY",
                        "GEMINI_MODEL",
                        "GEMINI_FREE_TIER_CONFIRMED",
                        "OPENAI_ENABLED",
                        "LLM_REQUIRE_LOCAL_PROCESSING",
                    )
                    if k in os.environ
                }
                if mode == "gemini"
                else {}
            ),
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
            PYTHONPATH="src:.",
            **runtime(mode),
            EXTRACTION_MAX_ATTEMPTS="10",
            PATH=os.environ["PATH"],
            AI_BACKEND_API_KEY=caller,
            LLM_GATEWAY_API_KEY=key,
            LLM_GATEWAY_BASE_URL=url,
            LLM_EXPECTED_GATEWAY_MODE="gemini",
        )
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                f"""from pytest_socket import socket_allow_hosts
socket_allow_hosts(['127.0.0.1','::1'],allow_unix_socket=True)
import uvicorn
uvicorn.run('{"tests.support:stack_app" if mode == "test" else "clinical.api:create"}',factory=True,fd={s.fileno()},access_log=False,log_level='error')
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
            and info["mode"] == info["provider"] == "gemini"
        )
        assert info["simulated"] is (mode == "test")
        assert info["model"] == MODELS["gemini"] and info["deployment"] == "gemini"
        assert (
            info["attempt_count"] == 1
            and info["retry"] == 0
            and info["fallback"] is False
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
                    "provider",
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
        assert features == ["agent_routing", "metadata_extraction"] * extraction
    return entries


def dataset():
    notes = decode(Path("tests/synthetic.json").read_bytes())
    if (
        len(notes) != 5
        or len({n["id"] for n in notes}) != 5
        or not all(permitted(ClinicalNoteIn.model_validate(n)) for n in notes)
    ):
        raise ValueError("unapproved samples")
    if [n["id"] for n in notes] != ["demo-" + i for i in "abcde"]:
        raise ValueError("unexpected order")
    return notes


def run(mode, path, report, label):
    socket_allow_hosts(["127.0.0.1", "::1"], allow_unix_socket=True)
    if mode == "gemini":
        cfg = Settings()
        if not cfg.local or cfg.llm_expected_gateway_mode != "gemini":
            raise SystemExit("Migrate backend configuration before cloud smoke")
    notes = dataset()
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
        health = gw.get(url[:-3] + "/health").json()
        if health["mode"] != "gemini" or health["simulated"] is not (mode == "test"):
            raise ValueError("origin")
        with backend(mode, url, key, caller) as http:
            records = report["records"]
            keys = []
            values = []
            for n, note in enumerate(notes, 1):
                if mode == "gemini" and query(proc, "stats")["provider"] > 8:
                    report["stop"] = "session_budget"
                    raise SystemExit("Insufficient budget for another pair")
                if n == 3 and mode == "test":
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
                report["stats"] = stats
                benchmark.write(path, report)
                if started != arrived:
                    raise SystemExit(
                        "POST did not reach lab"
                        if arrived < started
                        else "unexpected POST"
                    )
                entries = audit(gw, res, seen, mode, note)
                report["stats"] = query(proc, "stats")
                if mode == "gemini" and report["stats"]["provider"] > 10:
                    raise ValueError()
                records[-1]["gateway"] = entries
                benchmark.write(path, report)
                assert stats["lost"] == 0
                if res.status_code != 200:
                    if not (
                        mode == "gemini"
                        and stats["provider"] == 10
                        and entries
                        and entries[-1]["error"] == "session_budget"
                    ):
                        report["technical"] = report["status"] = "FAIL"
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
                assert boolean_control({"ok": row["matches"]})
                assert row["provider"] == res.headers["x-provider"] == "gemini"
                assert (
                    row["model"] == res.headers["x-provider-model"] == MODELS["gemini"]
                )
                assert row["result_id"] == UUID(res.headers["x-result-id"]) and row[
                    "gateway_request_id"
                ] == UUID(res.headers["x-gateway-request-id"])
                assert (
                    row["simulated"] == (mode == "test")
                    and res.headers["x-simulated"] == str(row["simulated"]).lower()
                )
                assert row["attempt_count"] == int(res.headers["x-extraction-attempts"])
                if mode == "test":
                    assert (
                        row["attempt_count"] == (3 if n == 3 else 1)
                        and int(res.headers["x-agent-model-calls"])
                        == row["attempt_count"]
                    )
                assert res.headers["x-action-source"] == "policy_enforced"
                assert (
                    int(res.headers["x-operation-attempts-used"])
                    == row["attempt_count"]
                )
                assert res.headers["x-action-sources"].split(",") == [
                    "model_selected"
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
                        "x-provider",
                        "x-provider-model",
                        "x-simulated",
                        "x-gateway-request-id",
                        "x-operation-attempts-used",
                    )
                )
                assert query(proc, "stats") == stats
                if mode == "gemini" and n < len(notes):
                    report["quality"] = assess(values, label)["status"]
                records[-1]["replay"] = True
                benchmark.write(path, report)
            stats = query(proc, "stats")
            assert stats["gateway"] == len(seen) and not stats["lost"]
            if mode == "test":
                assert stats["provider"] == 14 == len(seen)
            saved = asyncio.run(inspect_rows(mode, keys, caller=caller))
            assert len(saved) == len({row["result_id"] for row in saved}) == 5
            assert stats["provider"] == len(seen)
            report["technical"] = "PASS"
            print("technical PASS", mode, stats, "rows", 5, "replays", 5)
            if mode == "gemini":
                report["quality"] = assess(values, label)["status"]
                if report["quality"] != "PASS":
                    report["status"] = report["quality"]
                    raise SystemExit("quality failed or incomplete")
            report["status"] = "PASS"


def main(mode):
    if mode not in ("gemini", "test"):
        raise ValueError()
    label = mode + "-" + str(uuid4())
    path = Path("reports") / ("session-" + label + ".json")
    report = dict(
        mode=mode,
        simulated=mode == "test",
        started=datetime.now(UTC).isoformat(),
        status="INCOMPLETE",
        technical="INCOMPLETE",
        quality="NOT RUN",
        records=[],
    )
    if mode == "gemini":
        assess([], label)
    try:
        run(mode, path, report, label)
    except Exception:
        report["status"] = report["technical"] = "FAIL"
        raise
    finally:
        benchmark.write(path, report)
        print("report", path)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception:
        raise SystemExit("Stack inspection failed") from None
