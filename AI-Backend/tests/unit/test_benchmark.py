import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest


@pytest.fixture
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts").resolve()))
    import benchmark

    return benchmark


def test_units_and_groups(bench):
    metrics = bench.native_metrics(
        dict(
            load_duration=1000000,
            prompt_eval_count=3,
            prompt_eval_duration=500000000,
            eval_duration=2000000000,
            eval_count=12,
            total_duration=3000000000,
        )
    )
    assert (
        metrics["load_duration_ms"] == 1
        and metrics["total_duration_ms"] == 3000
        and metrics["eval_tokens_s"] == metrics["prompt_eval_tokens_s"] == 6
    )
    row = dict(layer="native", kind="routing", condition="warm", outcome="ok")
    rows = [row | dict(ms=i) for i in range(1, 21)]
    rows += [
        row | dict(ms=1000, outcome="http_timeout"),
        row | dict(ms=800, condition="cold"),
        row | dict(ms=1, condition="simulated"),
    ]
    metrics = bench.summary(rows)
    assert len(metrics) == 3
    warm = metrics["native/routing/warm"]
    assert (
        warm["p95_ms"] == 19
        and warm["median_ms"] == 10.5
        and warm["timeouts"] == warm["failed"] == 1
        and warm["success"] == 20
    )
    assert metrics["native/routing/cold"]["p95_ms"] == "N/A"


def test_payload_and_sanitized_failure(bench, tmp_path):
    from clinical.protocol import Correlation
    from tests.support import NOTES

    data = bench.build("routing", Correlation.fresh(), False)
    assert NOTES[0]["text"] not in json.dumps(data, ensure_ascii=False)
    assert (
        data["max_tokens"] == 48
        and data["gateway_options"]["caller_feature"] == "agent_routing"
    )

    def fail(req):
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        raise httpx.ConnectTimeout("SECRET_SENTINEL")

    with httpx.Client(
        transport=httpx.MockTransport(fail), base_url=bench.NATIVE
    ) as native:
        sample = bench.sample(
            SimpleNamespace(offline=False, native=native, digest=""),
            "native",
            "extraction",
        )
    assert sample["outcome"] == "connection_timeout"
    report = dict(
        mode="ollama", head="test", date="test", stack="NOT RUN", samples=[sample]
    )
    bench.save(report, tmp_path / "run")
    for path in tmp_path.iterdir():
        assert not any(
            v in path.read_text()
            for v in (
                "SENTINEL",
                NOTES[0]["text"],
                "messages",
                "You coordinate",
                "You extract",
            )
        )


def test_local_only_and_invalid_output(bench):
    def remote(req):
        return httpx.Response(200, json={"remote_host": "blocked"})

    with (
        httpx.Client(
            transport=httpx.MockTransport(remote), base_url=bench.NATIVE
        ) as http,
        pytest.raises(ValueError),
    ):
        bench.dimensions(http)
    assert not bench.check_answer("routing", '{"action":"save_result"}')
    assert bench.check_answer("schema", '{"ok":true}')


def test_budget_stops_run(bench, tmp_path):
    report = dict(mode="offline", samples=[])
    args = SimpleNamespace(seconds=0, preload=False, samples=3)
    bench.run(args, report, tmp_path / "report")
    assert report["stop"] == "budget" and not report["samples"]
