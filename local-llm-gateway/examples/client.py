"""Authenticated local configuration listing. Never performs inference."""

import os

import httpx

if __name__ == "__main__":
    with httpx.Client(trust_env=False, follow_redirects=False) as client:
        r = client.get(
            "http://127.0.0.1:8000/v1/models",
            headers={"Authorization": "Bearer " + os.environ["CLIENT_A_KEY"]},
        )
        print(r.status_code, [v["id"] for v in r.json().get("data", [])])
