import json
import os
import sys
from pathlib import Path

import httpx
from dotenv import dotenv_values

key = (
    os.getenv("AI_BACKEND_API_KEY")
    or dotenv_values(".env", interpolate=False)["AI_BACKEND_API_KEY"]
)
notes = json.loads(Path(sys.argv[1]).read_text())
assert isinstance(notes, list)
with httpx.Client(
    base_url="http://127.0.0.1:8001",
    headers={"Authorization": "Bearer " + key},
    trust_env=False,
    timeout=60,
) as client:
    for n, note in enumerate(notes, 1):
        r = client.post("/v1/tools/metadata_extraction", json=note)
        print(
            n,
            r.status_code,
            "simulated",
            r.headers.get("x-simulated", "unknown"),
            "request",
            r.headers.get("x-request-id"),
        )
        r.raise_for_status()
