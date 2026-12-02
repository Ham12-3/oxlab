FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS base

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

FROM base AS app
# Install dependencies first so code changes don't bust the layer cache.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

COPY README.md alembic.ini ./
COPY migrations ./migrations
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

RUN useradd --create-home --uid 10001 relay
USER relay

EXPOSE 8000
CMD ["uvicorn", "relay.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM base AS browser-worker
RUN apt-get update && apt-get install -y --no-install-recommends chromium libatomic1 && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 10001 relay
RUN install -d -o relay -g relay /run/relay-render
COPY --from=app /app /app
USER relay

FROM app AS default-runtime
