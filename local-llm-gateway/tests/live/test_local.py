import os

import httpx
import pytest


@pytest.mark.live
@pytest.mark.timeout(650)
async def test_local():
    assert os.getenv("RUN_LIVE") == "ollama"
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:8000", trust_env=False, timeout=630
    ) as client:
        assert (await client.get("/health")).json()["mode"] == "ollama"
        response = await client.post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer " + os.environ["CLIENT_A_KEY"]},
            json=dict(
                model="chat-smart",
                messages=[{"role": "user", "content": "Tulis OK."}],
                max_tokens=2,
                gateway_options=dict(retry=0, fallback_strategy="none"),
            ),
        )
        assert (
            response.status_code == 200
            and not response.json()["gateway_metadata"]["simulated"]
        )
        assert response.json()["choices"][0]["message"]["content"]
