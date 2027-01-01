FROM python:3.11-slim
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev && useradd -m gateway
COPY src src
COPY config config
COPY scripts/doctor.py scripts/doctor.py
ENV PATH="/app/.venv/bin:$PATH" PYTHONPATH="/app/src:/app" CONTAINER=true
USER gateway
CMD ["python","scripts/doctor.py","serve","container"]
