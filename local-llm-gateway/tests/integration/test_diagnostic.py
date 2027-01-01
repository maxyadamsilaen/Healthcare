import json

from tests.conftest import MIN
from tests.fixtures.diagnostic import current, observe, probe


async def test_lab_probe_is_local_single_and_redacted(lab):
    spans = {}
    observe(lab.s, spans)
    assert await probe(lab.s, MIN) == {"error": "policy"}
    assert not lab.m.calls
    body = MIN | dict(
        max_tokens=48,
        gateway_options=dict(
            require_local_processing=True, retry=0, fallback_strategy="none"
        ),
    )
    result = await probe(lab.s, body)
    sample = result["timing"]
    assert sample["wire_requests"] == len(lab.m.calls) == 1
    assert sample["wire_limit"] == 48 and not sample["wire_stream"]
    assert sample["adapter_ms"] > 0 and sample["provider_http"] == 200
    assert "expected" not in sample and MIN["messages"][0]["content"] not in json.dumps(
        sample
    )
    assert current.get() is None and not spans
