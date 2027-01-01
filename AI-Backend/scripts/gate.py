import json
from pathlib import Path

data = json.loads(Path("reports/coverage.json").read_text())


def score(parts, minimum):
    lines, branches, covered, hits = [
        sum(p[k] for p in parts)
        for k in ("num_statements", "num_branches", "covered_lines", "covered_branches")
    ]
    total = 100 * (covered + hits) / (lines + branches)
    print(
        f"lines {100 * covered / lines:.2f} branches {100 * hits / branches:.2f} combined {total:.2f} required {minimum}"
    )
    if total < minimum:
        raise SystemExit(1)


score([data["totals"]], 90)
critical = {
    "agent.py",
    "demo.py",
    "repository.py",
    "extraction.py",
    "models.py",
    "protocol.py",
    "prompt.py",
}
files = [r["summary"] for f, r in data["files"].items() if Path(f).name in critical]
assert len(files) == len(critical)
score(files, 95)
