"""Run the benchmark. Synthetic fixtures and live outputs stay separate."""

import argparse
import hashlib
import json
from pathlib import Path

import httpx

from evaluate import semantic_failures
from extractor import extract
from gateway import connect
from models import Note

ROOT = Path(__file__).parent
SAMPLES = "4ec274e714ab314e902095d305632cc10979d2df42e60881a29bdcae6a2ce98d"


def samples():
    raw = json.loads((ROOT / "data/clinical_notes.json").read_text(encoding="utf-8"))
    notes = [Note.model_validate(row) for row in raw]
    by_id = {n.id: n.text for n in notes}
    # Bind fixtures to reviewed inputs and limit cloud egress to those samples.
    digest = hashlib.sha256(json.dumps(by_id, sort_keys=True).encode()).hexdigest()
    if len(notes) != len(by_id) or digest != SAMPLES:
        raise ValueError("Demo supports only the reviewed synthetic samples")
    return notes


def mock_model():
    fixtures = json.loads((ROOT / "data/mock_responses.json").read_text(encoding="utf-8"))
    answers = {n.text: json.dumps(fixtures[n.id], ensure_ascii=False) for n in samples()}

    def complete(request):
        text = request["messages"][1]["content"]
        if text not in answers:
            raise OSError("No matching fixture")
        return answers[text], {}

    return complete


def run(notes, complete, directory):
    accepted, candidates, metrics = {}, {}, {}
    for note in notes:
        result, row = extract(note.text, complete)
        errors = None
        outcome = row["error"] or row["validation_status"]
        if result is not None:
            candidates[note.id] = result.model_dump()
        if row["validation_status"] == "validated_first_attempt":
            errors = semantic_failures(note.id, result)
            outcome = ", ".join(errors) or "PASS"
            if not errors:
                accepted[note.id] = candidates[note.id]
        metrics[note.id] = row | {"checks_failed": errors}
        print(note.id, outcome, row["latency_ms"], "ms", "estimated USD", row["estimated_cost_usd"])
        if row["token_source"] == "unknown":
            break  # Stop the batch on transport or protocol failure, including HTTP 429.
    directory.mkdir(parents=True, exist_ok=True)
    for name, value in (("results", accepted), ("candidates", candidates), ("metrics", metrics)):
        (directory / f"{name}.json").write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print("Reports:", directory)
    return len(accepted) == len(notes)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--live", action="store_true", help="Send synthetic notes through the cloud gateway"
    )
    args = parser.parse_args()
    notes = samples()
    if not args.live:
        print("MOCK | fixture replay | estimated tokens and hypothetical cost")
        return run(notes, mock_model(), ROOT / "output/mock")
    print("LIVE | Gemini via local gateway | estimated cost")
    with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False, timeout=50) as http:
        return run(notes, connect(http), ROOT / "output/live")


if __name__ == "__main__":
    try:
        raise SystemExit(0 if main() else 1)
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
