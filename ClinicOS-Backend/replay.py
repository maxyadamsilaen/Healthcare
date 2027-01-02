"""Inspect one captured response per note offline, without simulating retries."""

import json

from evaluate import semantic_failures
from extractor import correct, source_errors
from main import ROOT, samples
from models import Result


def replay():
    captures = json.loads((ROOT / "fixtures/gemini_first_responses.json").read_text())
    report = {}
    for note in samples():
        original = Result.model_validate(captures[note.id])
        result = correct(note.text, original)
        errors = source_errors(note.text, result)
        failures = semantic_failures(note.id, result)
        report[note.id] = {
            "schema": "pass",
            "corrected": result.model_dump() if result != original else None,
            "retry_requested": bool(errors),
            "source_errors": errors,
            "semantic_failures": failures,
            "accepted": not errors and not failures,
        }
    return report


if __name__ == "__main__":
    print(json.dumps(replay(), indent=2, ensure_ascii=False))
