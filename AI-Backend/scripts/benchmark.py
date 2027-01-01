"""Loopback diagnostics only. Never persist request or response content."""

import argparse
import asyncio
import json
import os
import platform
import re
import secrets
import statistics
import subprocess
import threading
import time
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import results
import stack
from pytest_socket import socket_allow_hosts

from clinical import agent
from clinical.config import Settings
from clinical.extraction import Operation, payload
from clinical.protocol import Correlation, InvalidOutput, content, decode, validate

MODEL = "gemma3:4b"
NATIVE = "http://127.0.0.1:11434"
NA = "N/A"


def command(*args):
    try:
        return subprocess.check_output(
            args, text=True, stderr=subprocess.DEVNULL, timeout=8
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return NA


async def postgres(mode):
    suffix = results.profile(mode)
    db = await results.connect(
        "healthcare_results" + suffix,
        "results_runtime" + suffix,
        results.runtime(mode)["RESULTS_PASSWORD"],
    )
    try:
        return (await db.fetchval("SHOW server_version")).split()[0]
    finally:
        await db.close()


def machine():
    return dict(
        os=platform.platform(),
        arch=platform.machine(),
        cpu=command("sysctl", "-n", "machdep.cpu.brand_string"),
        cores=command("sysctl", "-n", "hw.physicalcpu"),
        logical=os.cpu_count(),
        ram_bytes=command("sysctl", "-n", "hw.memsize"),
        gpu=next(
            (
                s.split(":")[-1].strip()
                for s in command("system_profiler", "SPDisplaysDataType").splitlines()
                if "Chipset Model" in s
            ),
            NA,
        ),
        gpu_utilization=NA,
        python=platform.python_version(),
        strands=command(
            ".venv/bin/python",
            "-c",
            "import importlib.metadata as m;print(m.version('strands-agents'))",
        ),
        litellm=command(
            "../local-llm-gateway/.venv/bin/python",
            "-c",
            "import importlib.metadata as m;print(m.version('litellm'))",
        ),
    )


@contextmanager
def monitor(row):
    stop = threading.Event()

    def watch():
        while not stop.is_set():
            entries = [
                v.split(maxsplit=2)
                for v in command("ps", "-Ao", "pcpu=,rss=,comm=").splitlines()
                if "ollama" in v.lower() or "llama-server" in v
            ]
            try:
                for key, i in (("cpu_pct", 0), ("rss_kib", 1)):
                    if entries:
                        row[key] = max(
                            row.get(key, 0), round(sum(float(e[i]) for e in entries), 2)
                        )
            except (ValueError, IndexError):
                pass
            stop.wait(1)

    worker = threading.Thread(target=watch, daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join(9)


def dimensions(http):
    info = http.post("/api/show", json={"model": MODEL}).raise_for_status().json()
    if (
        info.get("remote_host")
        or info.get("remote_model")
        or "completion" not in info["capabilities"]
    ):
        raise ValueError()
    tag = next(
        v
        for v in http.get("/api/tags").raise_for_status().json()["models"]
        if v["name"] == MODEL
    )
    if not re.fullmatch("[a-f0-9]{64}", tag["digest"]):
        raise ValueError()
    return dict(
        model=MODEL,
        digest=tag["digest"],
        quantization=tag["details"]["quantization_level"],
        ollama=http.get("/api/version").json()["version"],
    )


def loaded(http, digest):
    item = next(
        (
            v
            for v in http.get("/api/ps").raise_for_status().json()["models"]
            if v["name"] == MODEL
        ),
        None,
    )
    if not item:
        return {"condition": "cold"}
    if item["digest"] != digest:
        raise ValueError()
    return dict(
        condition="warm",
        context=item.get("context_length", NA),
        vram_bytes=item.get("size_vram", NA),
        placement="CPU"
        if item.get("size_vram") == 0
        else "GPU/hybrid"
        if item.get("size_vram")
        else NA,
    )


def build(kind, ids, offline):
    cfg = Settings(
        _env_file=None, llm_expected_gateway_mode="offline" if offline else "ollama"
    )
    note = json.loads(Path("tests/synthetic.json").read_text())[0]
    data = payload(cfg, note["text"], ids, 50)
    if kind == "routing":
        service = SimpleNamespace(
            gateway=SimpleNamespace(cfg=cfg), clock=time.monotonic, repo=None
        )
        op = Operation(service, None, None, ids, time.monotonic() + 55)
        sdk = agent.create_agent(op, agent.Router(op))
        specs = sdk.tool_registry.get_all_tool_specs()
        data["messages"][0]["content"] = sdk.system_prompt
        data["messages"][1]["content"] = json.dumps(
            {"tools": specs, "latest": op.control()}, separators=(",", ":")
        )
        data["gateway_options"]["caller_feature"] = "agent_routing"
        data["max_tokens"] = 48
        data["response_format"]["json_schema"].update(
            name="next_action", schema=agent.ACTION_SCHEMA
        )
    elif kind in ("short", "schema"):
        data["messages"] = [{"role": "user", "content": 'Return exactly {"ok":true}'}]
        data["max_tokens"] = 48
        data["response_format"]["json_schema"].update(
            name="control",
            schema={
                "type": "object",
                "required": ["ok"],
                "properties": {"ok": {"type": "boolean"}},
                "additionalProperties": False,
            },
        )
    return data


def native_metrics(data):
    result = {
        k + "_ms": round(data[k] / 1e6, 3)
        for k in (
            "load_duration",
            "prompt_eval_duration",
            "eval_duration",
            "total_duration",
        )
        if type(data.get(k)) is int
    }
    for key in ("prompt_eval", "eval"):
        if type(data.get(key + "_count")) is int:
            result[key + "_tokens"] = data[key + "_count"]
            if data.get(key + "_duration"):
                result[key + "_tokens_s"] = round(
                    data[key + "_count"] * 1e9 / data[key + "_duration"], 2
                )
    return result


def summary(samples):
    groups = {}
    for r in samples:
        key = "/".join([r["layer"], r["kind"], r["condition"]])
        groups.setdefault(key, []).append(r)
    output = {}
    for key, group in groups.items():
        values = sorted(r["ms"] for r in group if r["outcome"] == "ok")
        n = len(values)
        output[key] = dict(
            samples=len(group),
            success=n,
            failed=len(group) - n,
            timeouts=sum(
                "timeout" in r["outcome"] or r["outcome"] == "deadline" for r in group
            ),
            min_ms=min(values) if n else NA,
            median_ms=statistics.median(values) if n else NA,
            max_ms=max(values) if n else NA,
            p95_ms=values[(95 * n + 99) // 100 - 1] if n >= 20 else NA,
        )
    return output


def save(report, path):
    report["summary"] = summary(report["samples"])
    path.parent.mkdir(exist_ok=True)
    path.with_suffix(".json").write_text(json.dumps(report, indent=2))
    lines = [
        f"# {report['mode']} · {report['date']}",
        f"HEAD {report['head']}",
        f"Stack {report['stack']} · {report.get('stop', 'complete')}",
        "| Layer/workload/state | n | OK | failed | timeout | min ms | median ms | max ms | p95 ms |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    lines.extend(
        "| " + key + " | " + " | ".join(map(str, metrics.values())) + " |"
        for key, metrics in report["summary"].items()
    )
    for sample in report["samples"]:
        lines.append(f"\n{sample['trace']} · {sample['outcome']} · {sample['ms']} ms")
    for row in report.get("operations", []):
        lines.append(
            f"\n{row['trace']} · HTTP {row['http']} · {row['client_ms']} ms · {row['server_timing']}"
        )
    if "quality" in report:
        lines.append(f"\nQuality {report['quality']}")
    path.with_suffix(".md").write_text(
        "\n\n".join(lines[:3]) + "\n\n" + "\n".join(lines[3:]) + "\n"
    )


def check_answer(kind, raw):
    if kind == "short":
        return bool(raw.strip())
    if kind == "extraction":
        return bool(validate(raw))
    return decode(raw.encode()) == (
        {"action": "metadata_extraction"} if kind == "routing" else {"ok": True}
    )


def measure(row, data, ids, env):
    layer, kind = row["layer"], row["kind"]
    if layer == "native":
        if env.offline:
            return (
                "ok"
                if check_answer(
                    kind,
                    {
                        "short": "ok",
                        "schema": '{"ok":true}',
                        "routing": '{"action":"metadata_extraction"}',
                        "extraction": json.dumps(
                            {
                                k: []
                                for k in data["response_format"]["json_schema"][
                                    "schema"
                                ]["properties"]
                            }
                        ),
                    }[kind],
                )
                else "invalid"
            )
        body = dict(
            model=MODEL,
            messages=data["messages"],
            stream=False,
            options={"num_predict": data["max_tokens"]},
        )
        if kind != "short":
            body["format"] = data["response_format"]["json_schema"]["schema"]
        res = env.native.post("/api/chat", json=body, timeout=45)
        row["http"] = res.status_code
        output = res.raise_for_status().json()
        row.update(native_metrics(output))
        if output["model"] != MODEL or output.get("done_reason") != "stop":
            return "incomplete"
        raw = output["message"]["content"]
    else:
        if layer == "lite":
            result = stack.query(env.proc, "probe " + json.dumps(data))
            row.update(result.get("timing", {}))
            row["http"] = row.get("provider_http", NA)
            if "error" in result:
                return result["error"]
            output = result["data"]
            choice = output["choices"][0]
            raw = choice["message"]["content"]
            if choice["finish_reason"] != "stop" or choice["message"].get("tool_calls"):
                return "incomplete"
        else:
            res = env.gw.post("/chat/completions", json=data, timeout=45)
            row["http"] = res.status_code
            if res.status_code != 200:
                return "timeout" if res.status_code == 504 else "http_error"
            output = res.json()
            ids.capture(res.headers["x-request-id"])
            raw = content(output, ids, env.mode, routing=kind == "routing")
        for k in ("prompt_tokens", "completion_tokens"):
            row[k] = output.get("usage", {}).get(k, NA)
    return "ok" if check_answer(kind, raw) else "invalid_output"


def sample(env, layer, kind):
    ids = Correlation.fresh()
    data = build(kind, ids, env.offline)
    row = dict(
        layer=layer,
        kind=kind,
        trace=ids.trace,
        request=ids.request,
        max_tokens=data["max_tokens"],
        condition="simulated",
        http=NA,
        model="synthetic-small" if env.offline else MODEL,
        simulated=env.offline,
    )
    if not env.offline:
        row.update(loaded(env.native, env.digest))
    with monitor(row):
        start = time.monotonic()
        try:
            row["outcome"] = measure(row, data, ids, env)
        except httpx.ConnectTimeout:
            row["outcome"] = "connection_timeout"
        except httpx.ConnectError:
            row["outcome"] = "connection"
        except httpx.HTTPStatusError:
            row["outcome"] = "http_error"
        except (httpx.TimeoutException, TimeoutError):
            row["outcome"] = "http_timeout"
        except (InvalidOutput, json.JSONDecodeError):
            row["outcome"] = "invalid_output"
        except Exception:
            row["outcome"] = "protocol_error"
        row["ms"] = round((time.monotonic() - start) * 1000, 3)
    if layer == "gateway":
        deadline = time.monotonic() + 8
        while True:
            spans = stack.query(env.proc, "timings")
            usage = env.gw.get("/usage", params={"trace": ids.trace}).json()["data"]
            if usage or time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        if len(usage) != 1:
            stats = stack.query(env.proc, "stats")
            row["audit"] = (
                "not_received" if stats["gateway"] == env.arrived else "missing"
            )
            row["outcome"] = "audit_error" if row["outcome"] == "ok" else row["outcome"]
        else:
            env.arrived += 1
            rid = usage[0]["request_id"]
            detail = env.gw.get("/requests/" + rid).json()
            (attempt,) = detail["attempts"]
            if (
                detail["client_request_id"] != ids.request
                or detail["mode"] != env.mode
                or detail["simulated"] != env.offline
                or detail["model"] != row["model"]
                or detail["trace"] != ids.trace
                or detail["alias"] != "chat-fast"
                or detail["deployment"]
                not in (("a", "b") if env.offline else ("small",))
                or attempt["request_id"] != rid
                or attempt["status"] != detail["status"]
                or attempt["kind"] != "initial"
                or detail["feature"] != data["gateway_options"]["caller_feature"]
                or (ids.gateway and ids.gateway != rid)
            ):
                raise ValueError()
            row.update(
                spans[rid],
                gateway_id=rid,
                gateway_ms=detail["duration"],
                provider_ms=attempt["duration"],
                audit=detail["status"],
            )
    if layer != "native" and row["outcome"] == "ok":
        if (
            row.get("wire_requests") != 1
            or row["wire_stream"]
            or row["wire_limit"] != row["max_tokens"]
            or set(row["wire_changes"]) - {"stream"}
        ):
            row["outcome"] = "wire_mismatch"
    if not env.offline:
        row["after"] = loaded(env.native, env.digest)
    return row


def run(args, report, path):
    mode = report["mode"]
    offline = mode == "offline"
    key = secrets.token_hex(24)
    with ExitStack() as resources:
        native = resources.enter_context(
            httpx.Client(base_url=NATIVE, trust_env=False, timeout=6)
        )
        if not offline:
            report.update(dimensions(native))
        env = SimpleNamespace(
            native=native,
            arrived=0,
            mode=mode,
            offline=offline,
            digest=report.get("digest"),
        )
        end = time.monotonic() + args.seconds
        if (
            args.preload
            and not offline
            and loaded(native, env.digest)["condition"] == "cold"
        ):
            start = time.monotonic()
            warmup = report["preload"] = {"timeout_s": 100}
            with monitor(warmup):
                try:
                    res = native.post(
                        "/api/generate",
                        json={"model": MODEL, "prompt": "", "stream": False},
                        timeout=min(args.seconds, 100),
                    )
                    warmup.update(native_metrics(res.raise_for_status().json()))
                    warmup["http"] = res.status_code
                except httpx.TimeoutException:
                    report["stop"] = "preload_timeout"
                    return
                finally:
                    warmup["ms"] = round((time.monotonic() - start) * 1000, 3)
            warmup.update(loaded(native, env.digest))
            save(report, path)
            if warmup["condition"] != "warm":
                report["stop"] = "preload_failed"
                return
        for layer in ("native", "lite", "gateway"):
            if layer == "lite":
                proc, url = resources.enter_context(stack.lab(mode, key))
                env.proc = proc
                env.gw = resources.enter_context(
                    httpx.Client(
                        base_url=url,
                        headers={"Authorization": "Bearer " + key},
                        trust_env=False,
                        timeout=10,
                    )
                )
                if env.gw.get(url[:-3] + "/health/readiness").status_code != 200:
                    raise RuntimeError()
            for kind in (
                ("short", "schema", "routing", "extraction")
                if layer == "native"
                else ("routing", "extraction")
            ):
                warm = 0
                for _ in range(args.samples + 1):
                    if end - time.monotonic() < 46:
                        report["stop"] = "budget"
                        return
                    row = sample(env, layer, kind)
                    report["samples"].append(row)
                    save(report, path)
                    print(
                        layer,
                        kind,
                        row["condition"],
                        row["outcome"],
                        row["ms"],
                        flush=True,
                    )
                    if row["outcome"] != "ok":
                        if (
                            row.get("after", {}).get("condition") == "cold"
                            and "timeout" in row["outcome"]
                        ):
                            report["stop"] = "model_not_loaded"
                            return
                        if "timeout" in row["outcome"] or row["outcome"] == "deadline":
                            report["stop"] = "layer_timeout"
                            return
                        break
                    warm += row["condition"] != "cold"
                    if warm >= args.samples:
                        break
        report["audit_lost"] = stack.query(proc, "stats")["lost"]
        if report["audit_lost"]:
            report["stop"] = "audit_loss"
            return
    if not args.micro:
        if time.monotonic() + 60 >= end:
            report["stop"] = "budget"
            return
        report["stack"] = "INCOMPLETE"
        stack_path = Path("reports") / f"stack-{mode}.json"
        before = stack_path.stat().st_mtime_ns if stack_path.exists() else None
        try:
            with monitor(report.setdefault("stack_resources", {})):
                stack.main(mode, deadline=end, evidence=report)
        finally:
            if stack_path.exists() and stack_path.stat().st_mtime_ns != before:
                report["operations"] = json.loads(stack_path.read_text())
            if not offline:
                report["quality"] = json.loads(
                    Path("reports/quality-live.json").read_text()
                )["status"]


def main():
    socket_allow_hosts(["127.0.0.1", "::1"], allow_unix_socket=True)
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--preload", action="store_true")
    parser.add_argument("--micro", action="store_true")
    parser.add_argument("--samples", type=int, default=3, choices=range(1, 31))
    parser.add_argument("--seconds", type=int, default=720)
    parser.add_argument(
        "--label", choices=["baseline", "warm-baseline", "final"], default="final"
    )
    args = parser.parse_args()
    if not 46 <= args.seconds <= 3600:
        parser.error("seconds must be 46..3600")
    mode = "offline" if args.offline else "ollama"
    report = dict(
        mode=mode,
        date=datetime.now(UTC).isoformat(),
        head=command("git", "rev-parse", "HEAD"),
        label=args.label,
        machine=machine(),
        dirty=bool(command("git", "status", "--short")),
        requested=args.samples,
        budget_s=args.seconds,
        unit="ms",
        policy={
            "retry": 0,
            "fallback_strategy": "none",
            "alias": "chat-fast",
            "stream": False,
            "temperature": "provider_default",
        },
        samples=[],
        stack="NOT RUN",
    )
    path = Path("reports") / ("benchmark-" + mode + "-" + args.label)
    try:
        report["machine"]["postgresql"] = asyncio.run(postgres(mode))
        run(args, report, path)
    except (Exception, SystemExit) as exc:
        report["stop"] = (
            "quality_failed_or_incomplete"
            if report.get("quality") in ("FAIL", "INCOMPLETE")
            and report["stack"] == "PASS"
            else "stack_incomplete"
            if report["stack"] == "INCOMPLETE"
            else "dependency_unavailable"
        )
        report["error_type"] = type(exc).__name__
    finally:
        save(report, path)
    if "stop" in report or any(r["outcome"] != "ok" for r in report["samples"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
