# syntax=docker/dockerfile:1
# Build context: repository root (uv workspace).
FROM python:3.12-slim AS base

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml uv.lock .python-version ./
COPY packages/core packages/core
COPY packages/storage packages/storage
COPY packages/providers packages/providers
COPY services/api services/api
COPY services/ingest/pyproject.toml services/ingest/pyproject.toml
COPY services/ingest/src services/ingest/src

RUN uv sync --frozen --no-dev --package cloudpulse-api

RUN useradd --create-home --uid 10001 cloudpulse
USER cloudpulse

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"

CMD ["uvicorn", "cloudpulse_api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
