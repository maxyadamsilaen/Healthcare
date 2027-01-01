"""Server-side sequential example. Only operational metadata goes to stdout."""

import argparse
import os
import sys
import time
from pathlib import Path
from uuid import UUID, uuid4

import httpx
from dotenv import dotenv_values

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from clinical.config import MODELS
from clinical.demo import permitted
from clinical.models import ClinicalNoteIn, ClinicalNoteResult
from clinical.protocol import decode


def approved(raw):
    notes = decode(raw)
    if not isinstance(notes, list):
        notes = [notes]
    if not notes or not all(
        permitted(ClinicalNoteIn.model_validate(note)) for note in notes
    ):
        raise ValueError()
    return notes


def outcome(response, operation):
    h = response.headers
    if response.status_code != 200:
        return "failed", None
    try:
        for name in (
            "x-result-id",
            "x-request-id",
            "x-trace-id",
            "x-gateway-request-id",
        ):
            UUID(h[name])
        if (
            UUID(h["x-operation-id"]) != operation
            or h["x-simulated"] not in ("true", "false")
            or h["x-save-status"] not in ("saved", "already_saved")
            or not 0 <= int(h["x-extraction-attempts"]) <= 10
            or not 0 <= int(h["x-agent-model-calls"]) <= 10
            or not 1
            <= int(h["x-saved-attempts"])
            == int(h["x-operation-attempts-used"])
            <= 10
            or int(h["x-extraction-attempts"]) > int(h["x-operation-attempts-used"])
        ):
            raise ValueError()
        provider, model = h["x-provider"], h["x-provider-model"]
        if provider not in MODELS:
            legacy = {
                "offline": ("synthetic-small", "true"),
                "ollama": ("gemma3:4b", "false"),
            }
            if (
                legacy.get(provider) != (model, h["x-simulated"])
                or h["x-save-status"] != "already_saved"
                or h["x-extraction-attempts"] != "0"
                or h["x-agent-model-calls"] != "0"
            ):
                raise ValueError()
        elif MODELS[provider] != model:
            raise ValueError()
        result = decode(response.content)
        ClinicalNoteResult.model_validate(result)
        return h["x-save-status"], result
    except (KeyError, ValueError):
        return "unverified", None


def process(client, notes, operation=None, *, stop_on_failure=False):
    records = []
    for index, note in notes:
        key = operation or uuid4()
        record = dict(
            index=index,
            id=note.get("id") if isinstance(note, dict) else None,
            operation=key,
            status="unknown",
            result=None,
        )
        records.append(record)
        print(index, "operation", key, flush=True)
        start = time.monotonic()
        try:
            response = client.post(
                "/v1/tools/metadata_extraction",
                json=note,
                headers={"Idempotency-Key": str(key)},
            )
            status, value = outcome(response, key)
            record.update(status=status, result=value)
            h = response.headers
            print(
                index,
                response.status_code,
                status,
                "provider",
                h["x-provider"] if value else "unknown",
                "model",
                h["x-provider-model"] if value else "unknown",
                "simulated",
                h["x-simulated"] if value else "unknown",
                "extractions",
                h.get("x-extraction-attempts", "?"),
                "used",
                h.get("x-operation-attempts-used", "?"),
                "routing",
                h.get("x-agent-model-calls", "?"),
                "result_id",
                str(UUID(h["x-result-id"])) if value else "-",
                "seconds",
                round(time.monotonic() - start, 3),
            )
            if response.status_code == 429 or (stop_on_failure and value is None):
                break
        except httpx.TransportError:
            print(
                index,
                "transport_error",
                "simulated unknown",
                "seconds",
                round(time.monotonic() - start, 3),
            )
            if stop_on_failure:
                break
    return records


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--index", type=int)
    parser.add_argument("--key", type=UUID)
    parser.add_argument(
        "--port", type=int, default=int(os.getenv("BACKEND_PORT", "8001"))
    )
    args = parser.parse_args()
    try:
        notes = approved(args.file.read_bytes())
    except (OSError, ValueError, RecursionError):
        parser.error("Only reviewed synthetic samples are allowed")
    secret = (
        os.getenv("AI_BACKEND_API_KEY")
        or dotenv_values(".env", interpolate=False)["AI_BACKEND_API_KEY"]
    )
    items = list(enumerate(notes, 1))
    if args.index is not None:
        items = [pair for pair in items if pair[0] == args.index]
    if not items or (args.key and len(items) != 1):
        parser.error("Select one valid index per explicit key")
    with httpx.Client(
        base_url=f"http://127.0.0.1:{args.port}",
        headers={"Authorization": "Bearer " + secret},
        trust_env=False,
        timeout=60,
    ) as client:
        records = process(client, items, args.key, stop_on_failure=True)
        if any(r["result"] is None for r in records):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
