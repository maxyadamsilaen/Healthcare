import re

from pydantic import Field, PrivateAttr, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

MODELS = {"gemini": "gemini-3.5-flash-lite", "openai": "gpt-6-luna"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", hide_input_in_errors=True
    )
    ai_backend_api_key: SecretStr = SecretStr("")
    llm_gateway_api_key: SecretStr = SecretStr("")
    llm_gateway_base_url: str = "http://127.0.0.1:8000/v1"
    llm_expected_gateway_mode: str = "gemini"
    _test_database: bool = PrivateAttr(False)
    llm_require_local_processing: bool = False
    llm_model: str = "chat-fast"
    llm_response_format: str = "json_schema"
    llm_max_tokens: int = 512
    llm_http_timeout_seconds: float = Field(50, gt=0, le=50)
    request_deadline_seconds: float = Field(55, gt=0, le=55)
    max_concurrent_extractions: int = Field(1, ge=1, le=1)

    extraction_max_attempts: int = Field(10, ge=1, le=10)
    results_port: int = Field(55434, ge=1024, le=65535)
    results_password: SecretStr = SecretStr("")
    results_fingerprint_key: SecretStr = SecretStr("")

    @property
    def local(self):
        origin = re.fullmatch(
            r"http://127\.0\.0\.1:([1-9][0-9]{0,4})(?:/v1)?/?",
            self.llm_gateway_base_url,
        )
        return bool(
            origin
            and 0 < int(origin[1]) < 65536
            and not self.llm_require_local_processing
            and self.llm_expected_gateway_mode in MODELS
        )

    @property
    def valid(self):
        keys = [
            k.get_secret_value()
            for k in (self.ai_backend_api_key, self.llm_gateway_api_key)
        ]
        return (
            self.local
            and all(re.fullmatch(r"[!-~]+", v) for v in keys)
            and keys[0] != keys[1]
            and self.llm_model == "chat-fast"
            and self.llm_max_tokens == 512
            and self.llm_response_format == "json_schema"
        )

    @property
    def origin(self):
        return self.llm_gateway_base_url.rstrip("/").removesuffix("/v1")

    @property
    def simulated(self):
        return self._test_database

    @property
    def vendor_model(self):
        return MODELS[self.llm_expected_gateway_mode]
