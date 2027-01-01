"""Five synthetic notes, a local completion interface and per-note accounting."""

import hashlib
import json
import os
import time
from decimal import Decimal

from evaluate import IDS, ROOT, assess, decode, validate
from clinical.models import ClinicalNoteIn
from clinical.prompt import CLINICAL_EXTRACTION_SYSTEM_PROMPT

MODEL = "gemini-3.5-flash-lite"
DIGEST = "1dd28be62429dad147db7024b50a625eb2db3267170f45e6588c11bf8f9bc7e2"
SCHEMA = decode((ROOT / "AI-Backend/src/clinical/clinical_notes_de.json").read_bytes())
CORRECTION = "Return one valid JSON object with all five arrays. Keep uncertainty. Do not guess."


def dataset():
    raw = (ROOT / "data/clinical_notes.json").read_bytes()
    if len(raw) != 1245 or hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Official dataset changed")
    notes = [ClinicalNoteIn.model_validate(n).model_dump() for n in decode(raw)]
    if tuple(n["id"] for n in notes) != IDS:
        raise ValueError("Unexpected note IDs or order")
    return notes


def request(text, correction=False):
    prompt = CLINICAL_EXTRACTION_SYSTEM_PROMPT
    if correction:
        prompt += "\n" + CORRECTION
    return {
        "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": text}],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "clinical_note_result", "strict": True, "schema": SCHEMA},
        },
    }


def mock_model(notes):
    responses = decode((ROOT / "data/mock_responses.json").read_bytes())
    if set(responses) != set(IDS):
        raise ValueError("Missing or unexpected mock IDs")
    by_text = {n["text"]: responses[n["id"]] for n in notes}

    def complete(payload):
        return json.dumps(by_text[payload["messages"][1]["content"]], ensure_ascii=False)

    return complete


def estimate(text):
    return (len(text.encode("utf-8")) + 3) // 4


def cost(inputs, outputs, input_rate, output_rate):
    usd = (inputs * Decimal(input_rate) + outputs * Decimal(output_rate)) / 1_000_000
    return f"{usd:.8f}"


def metrics(note_id, mode, attempts, elapsed, inputs, outputs, source, errors):
    rates = [os.getenv("INPUT_USD_PER_MILLION", "0.30"), os.getenv("OUTPUT_USD_PER_MILLION", "2.50")]
    known = inputs is not None and outputs is not None
    return dict(
        note_id=note_id,
        mode=mode,
        model=MODEL if mode == "live" else "fixture-mock",
        success=not errors,
        errors=errors,
        attempts=attempts,
        latency_ms=round(elapsed * 1000, 3),
        input_tokens=inputs,
        output_tokens=outputs,
        token_source=source,
        price_model=MODEL,
        rate_date="2027-01-01",
        usd_per_million_in_out=rates,
        estimated_cost_usd=cost(inputs, outputs, *rates) if known else None,
        billed_cost_usd=None,
    )


def extract(note, complete):
    start = time.monotonic()
    inputs = outputs = 0
    result = None
    for attempt in (1, 2):
        payload = request(note["text"], correction=attempt == 2)
        try:
            raw = complete(payload)
        except Exception as exc:
            # A model/transport failure must never trigger a formatting retry.
            errors = ["completion: " + type(exc).__name__]
            inputs = outputs = None
            break
        inputs += estimate(json.dumps(payload, ensure_ascii=False))
        outputs += estimate(raw)
        try:
            result = validate(decode(raw))
        except (ValueError, RecursionError):
            errors = ["schema: correction exhausted"]
            continue
        errors = assess(note["id"], result)
        break
    row = metrics(
        note["id"],
        "mock",
        attempt,
        time.monotonic() - start,
        inputs,
        outputs,
        "estimated_utf8_bytes_div_4" if inputs is not None else "unknown",
        errors,
    )
    return result, row


def report(results, rows, directory):
    directory.mkdir(parents=True, exist_ok=True)
    for name, obj in [("results", results), ("metrics", rows)]:
        (directory / f"{name}.json").write_text(
            json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    print(json.dumps(results, indent=2, ensure_ascii=False))
    print("ID       Mode   Eval  Attempts  Latency ms  In/Out tokens  Estimated USD")
    for r in rows:
        status = "PASS" if r["success"] else "FAIL"
        print(
            f"{r['note_id']}  {r['mode']}   {status}  {r['attempts']:>8}  {r['latency_ms']:>10}   "
            f"{r['input_tokens']}/{r['output_tokens']}  {r['estimated_cost_usd']}"
        )
        for failure in r["errors"]:
            print("  ", failure)
    return all(r["success"] for r in rows)


def main():
    notes = dataset()
    complete = mock_model(notes)
    results, rows = {}, []
    print("MOCK | local timing | hypothetical tokens and Gemini list price | no provider calls")
    for note in notes:
        results[note["id"]], row = extract(note, complete)
        rows.append(row)
    return report(results, rows, ROOT / "output")


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
