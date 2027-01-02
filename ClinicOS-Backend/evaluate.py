"""Regression checks for the five supplied examples. Never used to build a prompt."""

import json
import sys
from pathlib import Path

from extractor import normalize, source_errors, unique
from models import Result

EXPECTED = {
    "note_01": {"Ibuprofen": {"active", "uncertain"}},
    "note_02": {"Ramipril": {"active"}, "Amlodipin": {"stopped"}, "HCT": {"uncertain"}},
    "note_03": {},
    "note_04": {"Fosfomycin": {"prescribed"}},
    "note_05": {"Metf...": {"uncertain"}},
}


def checks(key, result):
    meds = {normalize(m.name): m for m in result.medications}
    expected = EXPECTED[key]
    distinct = len(meds) == len(result.medications)
    yield "medications", distinct and meds.keys() == {normalize(name) for name in expected}
    for name, statuses in expected.items():
        med = meds.get(normalize(name))
        yield name + " status", med is not None and med.status in statuses
    doses = {k: normalize(m.dose or "") for k, m in meds.items()}
    flags = normalize(" ".join(result.uncertainty_flags))
    warnings = normalize(" ".join(result.allergies_or_warnings))
    actions = normalize(" ".join(result.follow_up_actions))
    symptoms = normalize(" ".join(result.symptoms))
    if key == "note_01":
        cough = "trockenen reizhusten" in symptoms and "3 tagen" in symptoms
        yield "cough without fever", cough and "fieber" not in symptoms
        conditional = "wiedervorstellung bei fieber > 38.5 c" in actions
        yield "conditional return", conditional and "viel trinken" in actions
        yield "as needed", doses.get("ibuprofen") == "400mg b. bed."
    elif key == "note_02":
        yield "regimens", doses == {"ramipril": "5mg 1-0-0", "amlodipin": "5mg", "hct": "12.5mg"}
        yield "proposed switch", "hct" in flags and "besprochen" in flags
        yield "edema", "knochelodem" in warnings or "knochelodem" in symptoms
        yield (
            "discontinuation context",
            "wegen knochelodem vor 2 wochen selbst abgesetzt" in warnings,
        )
    elif key == "note_03":
        yield "pending letter", "brief liegt noch nicht vor" in flags
        yield "unknown medication changes", "keine neuen medikamente bekannt" in flags
        yield "relative date", "nachsorge am kommenden dienstag" in actions and "dienstag" in flags
    elif key == "note_04":
        yield "no diagnosis or lab as symptom", not result.symptoms
        yield (
            "suspected allergy",
            all(
                "penicillin" in s and ("v.a." in s or "nicht gesichert" in s)
                for s in (warnings, flags)
            ),
        )
        yield "historical reaction", "exanthem 2018" in warnings
        yield "single dose", doses.get("fosfomycin") == "3g einmalgabe"
        yield "conditional review", "kontrolle nur bei persistenz" in actions
    elif key == "note_05":
        yield "unknown dose", doses.get("metf...") == ""
        yield "ambiguous evidence", all(x in flags for x in ("metf...", "1000?", "14.05"))
        yield "tentative interruption", "pause vor km-ct" in flags and "pause" not in actions
        yield (
            "verify",
            all(x in actions for x in ("dosierung", "genauer termin", "praxis", "verifiziert")),
        )


def semantic_failures(key, result):
    return [name for name, ok in checks(key, result) if not ok]


def evaluate(key, text, value):
    try:
        result = Result.model_validate(value)
    except ValueError:
        return ["schema or source"]
    if source_errors(text, result):
        return ["schema or source"]
    return semantic_failures(key, result)


if __name__ == "__main__":
    notes = json.loads(Path(__file__).with_name("data").joinpath("clinical_notes.json").read_text())
    results = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"), object_pairs_hook=unique)
    if not isinstance(results, dict) or results.keys() != EXPECTED.keys():
        sys.exit("Expected one accepted result per official note")
    failed = False
    for note in notes:
        key = note["id"]
        errors = evaluate(key, note["text"], results[key])
        print(key, errors or "PASS")
        failed |= bool(errors)
    sys.exit(failed)
