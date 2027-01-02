# ClinicOS Backend

This Python CLI extracts five fields from synthetic German clinical notes. The offline demo needs no credentials, database or running services.

## Run offline

From this directory with Python 3.11+ and Make, run these two commands.

```sh
make setup
make demo
```

Setup creates a virtual environment and installs Pydantic and HTTPX. The demo uses fixed responses with the same prompt builder, schema and checks as live mode. It exercises the pipeline without measuring model quality.

- `make test` runs unit tests, mutations and simulated HTTP requests.
- `make evaluate` checks the saved mock results independently.
- `.venv/bin/python replay.py` inspects the five synthetic responses in `fixtures/gemini_first_responses.json`. Some contain known errors. Replay shows which inputs would trigger correction without making a model call.

## How it works

1. `main.py` verifies the fingerprint of the five official inputs. The extractor receives only the note text and a completion function.
2. `models.py` defines the strict response schema for both the request and Python parsing.
3. `extractor.py` removes exact duplicates and converts a verified question-mark dose to null while preserving its evidence in the flags. It checks numeric evidence, immediate negation, drug names and adjacent doses in mg or g. It allows a duration to move within a supported symptom phrase.
4. A hard error triggers one targeted correction. The system message contains trusted instructions. The user message carries the note, previous candidate and field-level feedback. Malformed JSON becomes null in the feedback. Gateway failures stop the batch.
5. `evaluate.py` checks expected facts for these five examples. Benchmark failures never trigger another request.

Free-text comparisons normalize case, punctuation and common umlaut spellings. Inconclusive wording produces a non-blocking `quote_warnings` entry. Review these warnings manually. Unsupported free-text additions can pass both validation and the benchmark.

## Correction outcomes

- `validated_first_attempt` indicates successful schema and source validation. The benchmark can still reject the result.
- `corrected_unverified` indicates a structurally valid second response. No source check, clinical evaluation or deterministic repair runs on that response. A true `correction_applied` means a correction candidate was returned. It does not certify that the original errors were fixed.
- `failed` indicates a terminal error. No third request is possible.

Find reports under `output/mock/` or `output/live/`. `metrics.json` records status, warnings, latency, token counts and estimated cost per note. `candidates.json` contains all parsed final candidates for offline review. `results.json` includes only first responses that passed the benchmark. The demo exits nonzero for incomplete acceptance, including pending corrections. Run `.venv/bin/python evaluate.py output/live/candidates.json` on a complete batch to evaluate independently. Evaluation never calls a model or modifies the saved results. In metrics, `checks_failed: null` means benchmark checks did not run. Token counts, latency and estimated cost cover both calls when applicable.

## Optional live run

Follow the [gateway setup](../local-llm-gateway/README.md) for an authorized Gemini deployment. The CLI expects a running, non-simulated gateway on `127.0.0.1:8000`, alias `chat-fast`, and the gateway client credential in `LLM_GATEWAY_API_KEY`. Keep vendor keys in the gateway. Local-only mode blocks live calls.

Run `make demo-live` only when cloud processing and possible charges are acceptable. This sends up to ten completion requests for the synthetic samples. Results go to `output/live/`. The HTTP adapter verifies readiness, model alias and response metadata. It does not start the gateway or retry HTTP 429.

Latency measures extraction including retries. Usage comes from the gateway when available. Otherwise the estimate uses UTF-8 bytes divided by four, rounded up. The illustrative cost rates are USD 0.30 per million input tokens and USD 2.50 per million output tokens. These figures are estimates, not invoices. A transport failure leaves cost unknown.

## Decision Log

- I started with the five-field Pydantic contract and derived the requested JSON schema from it.
- I kept dose checks strict and surfaced inconclusive wording for review to avoid unnecessary retries.
- I kept the model adapter replaceable so reviewers can reproduce the checks offline.
- AI assisted with implementation and test design. Fixture success alone could not establish live model quality.
- With another day I would evaluate unseen German examples and measure false acceptances and rejections.
