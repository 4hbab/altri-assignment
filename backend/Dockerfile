# syntax=docker/dockerfile:1
# FastAPI backend image, used by both the one-shot `seed` service and `api` (docker-compose.yml).
# Build context: the REPOSITORY ROOT (so seed.json can be copied in); see backend/Dockerfile.dockerignore.
FROM ghcr.io/astral-sh/uv:0.11.32 AS uv

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app

# Dependencies first (cached unless the lock changes). Runtime dependencies only.
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend/alembic.ini ./alembic.ini
COPY backend/alembic ./alembic
COPY backend/app ./app
# app/seed.py finds it next to the package: /app/seed.json
COPY seed.json ./seed.json

RUN useradd --system --uid 10001 --no-create-home app
USER app
EXPOSE 8000
HEALTHCHECK --interval=3s --timeout=3s --start-period=5s --retries=20 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2).status == 200 else 1)"]
# One worker: real-time fan-out is in-process. The clock anchor is a DB row (INT-4), so restarts keep it.
# Clients only ever send a 15-byte ping on the team WebSocket, so frames are capped at 4 KiB.
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--ws-max-size", "4096"]
