"""Fact checks for the versioned synthetic dataset, separate from auto-save."""

import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from clinical.models import ClinicalNoteResult

REFERENCE = json.loads(
    (Path(__file__).resolve().parents[1] / "tests/facts-v2.json").read_text()
)
BAD = {"missing", "contradiction", "unsupported"}


def boolean_control(value):
    return isinstance(value, dict) and set(value) == {"ok"} and value["ok"] is True


def norm(value):
    return re.sub(
        r"\s+",
        " ",
        value.casefold()
        .replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace(",", "."),
    ).strip()


def match(rule, record):
    if record is None:
        return "unassessable", "sample_missing"
    items = [item for field in rule["field"].split("|") for item in record[field]]
    patterns = rule["patterns"]
    if rule.get("unsupported_text"):
        if any(
            not re.search(patterns[0], norm(t))
            or re.search(
                r"kopfschmerz|schwindel|latex|erdnuss|sulfonamid|pollen|nussallerg|atemnot",
                norm(t),
            )
            for t in items
        ):
            return "unsupported", "unexpected_fact"
        return "matched", "none_added"
    if rule.get("unsupported"):
        seen = set()
        for med in items:
            name = norm(med["name"])
            index = next(
                (i for i, p in enumerate(patterns) if re.fullmatch(p, name)), None
            )
            if index is None or index in seen:
                return "unsupported", "unknown_or_duplicate"
            seen.add(index)
        return "matched", "none_added"
    if "dose" in rule:
        drug = next(
            (m for m in items if re.fullmatch(patterns[0], norm(m["name"]))), None
        )
        if drug is None:
            return "missing", "drug_missing"
        if drug["status"] != rule["status"]:
            return "contradiction", "wrong_status"
        dose = drug["dose"]
        if rule["dose"] is None:
            if dose is not None:
                return "contradiction", "invented_dose"
        elif dose is None or not re.fullmatch(rule["dose"], norm(dose)):
            return "contradiction", "dose_or_unit"
        return "matched", "drug_tuple"
    if rule.get("single"):
        items = [m["name"] + " " + (m["dose"] or "") for m in items]
    texts = [norm(item["name"] if isinstance(item, dict) else item) for item in items]
    candidates = [t for t in texts if re.search(patterns[0], t)]
    if rule["kind"] == "forbidden":
        if any(not re.search(rule.get("unless", "(?!)"), t) for t in candidates):
            return "contradiction", "forbidden"
        return "matched", "absent"
    if any(re.search(rule.get("reject", "(?!)"), t) for t in candidates):
        return "contradiction", "incompatible"
    if rule.get("all_candidates") and candidates:
        if not all(all(re.search(p, t) for p in patterns) for t in candidates):
            return "contradiction", "qualifier_changed"
    if any(all(re.search(p, t) for p in patterns) for t in candidates):
        return "matched", "complete"
    return "missing", "detail_missing"


def evaluate(values):
    if len(values) > len(REFERENCE["cases"]):
        raise ValueError("unexpected_case_count")
    report = {"version": REFERENCE["version"], "cases": {}}
    findings = []
    for idx, case in enumerate(REFERENCE["cases"]):
        value = values[idx] if idx < len(values) else None
        invalid = False
        try:
            if value is not None:
                value = ClinicalNoteResult.model_validate(value).model_dump()
        except ValueError:
            value = None
            invalid = True
        facts = {}
        for rule in REFERENCE["rules"]:
            if rule["case"] != case:
                continue
            code, reason = match(rule, value)
            if invalid:
                reason = "schema_invalid"
            facts[rule["id"]] = {"finding": code, "reason": reason}
            if rule["critical"] and code in BAD:
                findings.append(rule["id"])
        report["cases"][case] = {
            "facts": facts,
            "counts": dict(Counter(f["finding"] for f in facts.values())),
        }
    totals = sum((Counter(c["counts"]) for c in report["cases"].values()), Counter())
    status = "INCOMPLETE" if totals["unassessable"] else "FAIL" if findings else "PASS"
    return report | dict(
        status=status,
        applicable=sum(totals.values()) - totals["unassessable"],
        totals=dict(totals),
        critical_failures=findings,
    )


def assess(values, label):
    report = evaluate(values) | dict(date=datetime.now(UTC).isoformat(), source=label)
    path = Path("reports") / f"quality-{label}"
    path.parent.mkdir(exist_ok=True)
    path.with_suffix(".json").write_text(json.dumps(report, indent=2))
    lines = [f"# {label} {report['status']}", str(report["totals"])]
    for case in report["cases"].values():
        lines.extend(
            f"- {name} {v['finding']} ({v['reason']})"
            for name, v in case["facts"].items()
        )
    path.with_suffix(".md").write_text("\n\n".join(lines))
    return report
