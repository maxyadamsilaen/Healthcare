import asyncio

import httpx

from .protocol import Failure, decode, upstream


class Gateway:
    def __init__(self, cfg, http):
        self.cfg, self.http = cfg, http

    async def send(self, path, *, data=None, ids=None):
        headers = (
            {
                "Authorization": "Bearer "
                + self.cfg.llm_gateway_api_key.get_secret_value()
            }
            if path.startswith("/v1/")
            else {}
        )
        try:
            async with self.http.stream(
                "GET" if data is None else "POST",
                self.cfg.origin + path,
                json=data,
                headers=headers,
            ) as response:
                if ids and "x-request-id" in response.headers:
                    ids.capture(response.headers["x-request-id"])
                raw = bytearray()
                async for block in response.aiter_bytes():
                    if len(block) + len(raw) > 262144:
                        raise ValueError()
                    raw.extend(block)
                if response.status_code != 200 and response.status_code != 400:
                    upstream(
                        response.status_code, None, response.headers.get("retry-after")
                    )
                body = decode(bytes(raw))
                if response.status_code != 200:
                    upstream(response.status_code, body, None)
                if not isinstance(body, dict):
                    raise ValueError()
                return body
        except httpx.TimeoutException:
            raise Failure(504, "gateway_timeout") from None
        except httpx.TransportError:
            raise Failure(503, "gateway_unavailable") from None
        except (ValueError, RecursionError, httpx.HTTPError):
            raise Failure(502, "gateway_error") from None

    async def check(self):
        if not self.cfg.local:
            raise Failure(503, "local_processing_required")
        if not self.cfg.valid:
            raise Failure(503, "gateway_configuration_error")
        async with asyncio.timeout(4):
            mode = self.cfg.llm_expected_gateway_mode
            for path in ("/health", "/health/readiness"):
                info = await self.send(path)
                if (
                    info.get("mode") != mode
                    or info.get("provider") != mode
                    or info.get("model") != self.cfg.vendor_model
                    or info.get("processing") != "cloud"
                    or info.get("simulated") is not self.cfg.simulated
                ):
                    raise Failure(503, "gateway_configuration_error")
                if path.endswith("readiness") and info.get("ready") is not True:
                    raise Failure(503, "gateway_unavailable")
            models = (await self.send("/v1/models")).get("data")
            if not isinstance(models, list) or not any(
                isinstance(m, dict) and m.get("id") == self.cfg.llm_model
                for m in models
            ):
                raise Failure(503, "gateway_configuration_error")

    async def complete(self, data, ids):
        return await self.send("/v1/chat/completions", data=data, ids=ids)
