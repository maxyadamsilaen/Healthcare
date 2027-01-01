"""Summarize a single stack session. This command never starts inference."""

import json
import re
import statistics
from pathlib import Path


def summary(records):
    values = {}

    def add(key, value):
        values.setdefault(key, []).append(value)

    for row in records:
        if row["http"] != 200 or not row.get("replay"):
            continue
        add("client", row["client_ms"])
        for name, value in re.findall(r"([a-z]+);dur=([0-9.]+)", row["server_timing"]):
            add(name, float(value))
        for post in row["gateway"]:
            add(post["feature"] + "_provider", post["provider_ms"])
    result = {}
    for key, raw in values.items():
        nums = sorted(raw)
        n = len(nums)
        result[key] = dict(
            n=n,
            min_ms=nums[0],
            median_ms=statistics.median(nums),
            max_ms=nums[-1],
            p95_ms=nums[(95 * n + 99) // 100 - 1] if n >= 20 else None,
        )
    return result


def write(path, report):
    records = report["records"]
    calls = [post for row in records for post in row.get("gateway", [])]
    report.update(
        timings=summary(records),
        successful=sum(r.get("replay", False) for r in records),
        failures=[r["http"] for r in records if r["http"] != 200],
        tokens={
            k: sum(p[k] for p in calls)
            if calls and all(type(p[k]) is int for p in calls)
            else None
            for k in ("inputs", "outputs")
        },
        token_source="synthetic" if report["mode"] == "test" else "provider_usage",
        cost_usd=None,
    )
    path.write_text(json.dumps(report, indent=2))
    lines = [
        f"# {report['mode']} · {report['status']} · {report['successful']}/5",
        f"Tokens ({report['token_source']}) {report['tokens']} · USD unknown · HTTP failures {report['failures']}",
        "| Stage | n | min ms | median ms | max ms | p95 ms |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, metrics in report["timings"].items():
        lines.append(
            "| "
            + name
            + " | "
            + " | ".join(str(v) if v is not None else "N/A" for v in metrics.values())
            + " |"
        )
    path.with_suffix(".md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    root = Path("reports")
    paths = list(root.glob("session-*.json"))
    if not paths:
        raise SystemExit("No stack session")
    path = max(paths, key=lambda p: p.stat().st_mtime_ns)
    report = json.loads(path.read_text())
    write(path, report)
    print(path.with_suffix(".md").read_text())
    if report["status"] != "PASS":
        raise SystemExit(1)
