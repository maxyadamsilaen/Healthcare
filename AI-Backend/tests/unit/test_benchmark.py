import json

from scripts.benchmark import summary, write
from tests.support import NOTE


def sample(n=1):
    return dict(
        http=200,
        replay=True,
        client_ms=n,
        server_timing="routing;dur=3.23, transaction;dur=1.01",
        gateway=[dict(feature="agent_routing", provider_ms=2.01, inputs=13, outputs=8)],
    )


def test_timing():
    rows = [sample(i) for i in range(1, 21)]
    stats = summary(
        rows + [sample(100) | dict(http=504), sample(400) | dict(replay=False)]
    )
    assert stats["client"] == dict(n=20, min_ms=1, median_ms=10.5, max_ms=20, p95_ms=19)
    assert summary(rows[:5])["client"]["p95_ms"] is None
    assert (
        stats["routing"]["median_ms"] == 3.23
        and stats["transaction"]["median_ms"] == 1.01
    )
    assert stats["agent_routing_provider"]["median_ms"] == 2.01


def test_partial_report(tmp_path):
    report = dict(mode="test", records=[sample(), dict(http=429)], status="INCOMPLETE")
    path = tmp_path / "test.json"
    write(path, report)
    data = json.loads(path.read_text())
    assert (
        data["successful"] == 1
        and data["failures"] == [429]
        and data["tokens"] == {"inputs": 13, "outputs": 8}
    )
    assert (
        data["cost_usd"] is None and "INCOMPLETE" in path.with_suffix(".md").read_text()
    )
    assert NOTE["text"] not in path.read_text()
    report["records"][0]["gateway"][0]["inputs"] = None
    write(path, report)
    assert report["tokens"]["inputs"] is None
