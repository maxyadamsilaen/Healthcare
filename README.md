# Healthcare

[ClinicOS Backend](ClinicOS-Backend/README.md) is a Python CLI that extracts structured metadata from five synthetic German clinical notes. It records symptoms, medications, allergies or warnings, follow-up actions and uncertainty. This repository is a coding exercise, not a clinical tool.

## Run locally

Use Python 3.11 or later and Make. From the repository root, run:

```sh
make setup
make demo
```

Setup installs Pydantic and HTTPX in `ClinicOS-Backend/.venv`. The default demo uses fixed responses and the real extraction and evaluation code. **Offline execution requires no Gateway, API keys, PostgreSQL or Docker.** The demo does not measure a live model.

```sh
make test
make evaluate
```

The tests include mutation checks and simulated HTTP requests. Evaluation reads the most recent mock results, so run the demo first. Reports are local to `ClinicOS-Backend/output/mock/`:

| File | Contents |
| --- | --- |
| `results.json` | First responses that passed validation and the benchmark |
| `candidates.json` | All parsed final candidates, including unverified corrections |
| `metrics.json` | Per-note attempts, errors, warnings, latency, token counts and estimated cost |

## How it works

1. The CLI checks the input fingerprint and processes one note at a time. The extractor receives the note text without the benchmark ID.
2. A strict Pydantic schema defines the output. Python checks source evidence and applies limited deterministic repairs. A hard error can trigger one targeted correction, for at most two calls per note.
3. A second response receives schema checks only and remains `corrected_unverified`. Independent evaluation never calls a model. Inspect warnings manually because unsupported free text can pass the checks.

See the [Decision Log](ClinicOS-Backend/README.md#decision-log) and [offline replay instructions](ClinicOS-Backend/README.md#run-offline).

## Optional live mode

The [local LLM Gateway](local-llm-gateway/README.md) is a separate reusable HTTP service. It handles authentication, provider access and PostgreSQL audit logging. ClinicOS expects a non-simulated Gemini deployment on `127.0.0.1:8000` with the `chat-fast` alias. Keep vendor credentials inside the Gateway. Supply only the Gateway client credential to ClinicOS through `LLM_GATEWAY_API_KEY`.

After verifying the [Gateway configuration](local-llm-gateway/README.md) and [client contract](local-llm-gateway/docs/client-integration.md), use an authorized running deployment only if cloud processing, quota and billing policies permit it. The following command sends the five synthetic notes to Gemini and may incur charges:

```sh
make -C ClinicOS-Backend demo-live
```

Review `ClinicOS-Backend/output/live/metrics.json`. For a complete batch, evaluate candidates offline from the repository root:

```sh
ClinicOS-Backend/.venv/bin/python ClinicOS-Backend/evaluate.py ClinicOS-Backend/output/live/candidates.json
```

A nonzero demo exit can indicate rejected or pending candidates. Do not repeat a session to bypass provider or Gateway limits.
