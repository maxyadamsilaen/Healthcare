FROM python:3.11-slim
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev && useradd -m gateway
COPY src src
COPY config config
COPY tests/fixtures tests/fixtures
COPY tests/__init__.py tests/__init__.py
ENV PATH="/app/.venv/bin:$PATH" PYTHONPATH="/app/src:/app" CONTAINER=true
USER gateway
CMD ["uvicorn","gateway.interface.api:create","--factory","--host","0.0.0.0","--no-access-log","--log-level","warning"]
