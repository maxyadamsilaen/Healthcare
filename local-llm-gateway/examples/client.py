import asyncio
import os
import sys
import time
from uuid import uuid4

import httpx
from openai import AsyncOpenAI

BASE = "http://127.0.0.1:8000/v1"
MESSAGES = [{"role": "user", "content": "Tulis kata contoh dengan huruf kapital."}]
PATH = "/chat/completions"


async def compare(client, max_tokens=32):
    results = []
    for name in ("chat-fast", "chat-smart"):
        start = time.monotonic()
        try:
            result = await client.post(
                PATH,
                json=dict(
                    model=name,
                    messages=MESSAGES,
                    max_tokens=max_tokens,
                    gateway_options={"fallback_strategy": "none"},
                ),
            )
            result.raise_for_status()
            data = result.json()
            row = dict(
                alias=name,
                **data["gateway_metadata"],
                latency_ms=int((time.monotonic() - start) * 1000),
                tokens=data.get("usage"),
                text=data["choices"][0]["message"]["content"][:100],
            )
        except httpx.HTTPError as error:
            row = dict(
                alias=name,
                error=type(error).__name__,
                status=error.response.status_code
                if isinstance(error, httpx.HTTPStatusError)
                else None,
            )
        print(row, flush=True)
        results.append(row)
    return results


async def trace(client, tid):
    offset = 0
    while True:
        page = (
            (await client.get("/usage", params=dict(trace=tid, offset=offset)))
            .raise_for_status()
            .json()
        )
        for row in page["data"]:
            print(
                (await client.get("/requests/" + row["request_id"]))
                .raise_for_status()
                .json()
            )
        offset += len(page["data"])
        if offset >= page["totals"]["requests"]:
            break
    print("trace", tid, page["totals"])


async def clients(a, b):
    tid = str(uuid4())
    opts = dict(client_trace_id=tid)
    async with AsyncOpenAI(
        base_url=BASE,
        api_key=os.environ["CLIENT_A_KEY"],
        max_retries=0,
        http_client=httpx.AsyncClient(trust_env=False),
    ) as sdk:
        one, two = await asyncio.gather(
            sdk.chat.completions.create(
                model="chat-auto",
                messages=MESSAGES,
                extra_body={"gateway_options": opts},
            ),
            b.post(
                PATH,
                json=dict(
                    model="chat-auto",
                    messages=MESSAGES,
                    response_format=dict(type="json_object"),
                    gateway_options=opts,
                ),
            ),
        )
    rid = one.gateway_metadata["request_id"]
    assert two.status_code == 200 and two.headers["x-request-id"] != rid
    assert (await b.get("/requests/" + rid)).status_code == 404
    assert "chat-smart" not in [
        m["id"] for m in (await b.get("/models")).json()["data"]
    ]
    for body in [
        dict(model="chat-smart"),
        dict(
            model="chat-auto",
            gateway_options=dict(
                fallback_strategy="specified", fallback_models=["chat-smart"]
            ),
        ),
    ]:
        assert (
            await b.post(PATH, json=dict(messages=MESSAGES, **body))
        ).status_code == 403
    for http in (a, b):
        async with asyncio.timeout(10):
            while (await http.get("/usage", params={"trace": tid})).json()["totals"][
                "requests"
            ] != 1:
                await asyncio.sleep(0.1)
    print(
        "trace",
        tid,
        "A",
        rid,
        "B",
        two.headers["x-request-id"],
        "rows A=1 B=1 restricted=403 cross-read=404",
    )


async def main(command):
    def http(key):
        return httpx.AsyncClient(
            base_url=BASE,
            headers={"Authorization": "Bearer " + os.environ[key]},
            trust_env=False,
            timeout=630,
        )

    async with http("CLIENT_A_KEY") as a, http("CLIENT_B_KEY") as b:
        if command == "trace":
            return await trace(
                b if os.getenv("CLIENT") == "b" else a, os.environ["TRACE_ID"]
            )
        if command == "clients":
            return await clients(a, b)
        if command in ("demo", "ollama"):
            res = (
                await a.post(
                    PATH,
                    json=dict(
                        model="chat-fast",
                        messages=MESSAGES,
                        **({"max_tokens": 4} if command == "ollama" else {}),
                    ),
                )
            ).raise_for_status()
            print(BASE[:-3] + "/docs", res.json()["gateway_metadata"])
            if command == "demo":
                return
        if command == "ollama":
            async with a.stream(
                "POST",
                PATH,
                json=dict(
                    model="chat-fast", stream=True, max_tokens=4, messages=MESSAGES
                ),
            ) as response:
                chunks = [line async for line in response.aiter_lines() if line]
                assert chunks[-1] == "data: [DONE]"
                print("SSE ok", len(chunks), flush=True)
        rows = await compare(a, 4 if command == "ollama" else 32)
        assert all("model" in r for r in rows) and rows[0]["model"] != rows[1]["model"]
        if command == "ollama":
            assert all(not r["simulated"] for r in rows)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
