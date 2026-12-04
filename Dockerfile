FROM node:24-bookworm-slim AS frontend-builder

WORKDIR /app

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim AS backend-builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY backend/pyproject.toml backend/uv.lock backend/README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

COPY backend/src ./src
COPY backend/db ./db
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev

FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 nginx supervisor postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 offerpilot \
    && useradd --uid 10001 --gid offerpilot --home-dir /app --no-create-home --shell /usr/sbin/nologin offerpilot \
    && mkdir -p /data \
    && chown offerpilot:offerpilot /data \
    && rm -f /etc/nginx/sites-enabled/default

WORKDIR /app

COPY --from=backend-builder /app/.venv /app/.venv

RUN /app/.venv/bin/playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY --from=backend-builder --chown=offerpilot:offerpilot /app /app
COPY --from=frontend-builder /app/dist /usr/share/nginx/html

COPY deploy/nginx.conf /etc/nginx/conf.d/offerpilot.conf
COPY deploy/nginx-main.conf /etc/nginx/nginx.conf
COPY deploy/supervisord.conf /app/supervisord.conf
COPY deploy/entrypoint.sh /usr/local/bin/offerpilot-entrypoint
COPY deploy/seed_config.py /app/seed_config.py

RUN chmod +x /usr/local/bin/offerpilot-entrypoint

EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/', timeout=3); urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"]

ENTRYPOINT ["/usr/local/bin/offerpilot-entrypoint"]