# Relay

A learning clone of Oxylabs: a proxy gateway with IP rotation and a scraping API on top.
This file overrides `../CLAUDE.md` and `../SPEC.md`, which belong to a different project.

## Layout
- `python/` one uv project. `src/relay/` (API, pool manager, workers, parsers, MCP), `src/target_sim/`
- `gateway/` Go proxy gateway
- `dashboard/` Next.js dashboard
- `infra/` tinyproxy, Prometheus, Grafana config
- `loadtest/` Locust

## Commands (run from `python/`)
- Install: `uv sync`
- Tests: `uv run pytest -q` (needs `docker compose up -d postgres redis` first)
- Lint: `uv run ruff check . && uv run ruff format --check . && uv run mypy`
- Migrations: `uv run alembic upgrade head`
- Full stack (repo root): `docker compose up --build`

## Rules
- Only scrape target-sim, the toscrape.com sites, and sites the user adds. Never collect personal data.
- Never solve CAPTCHAs. Report the job as blocked.
- Never call real Anthropic or external sites in tests. Mock them; use saved HTML fixtures.
- Secrets only in `.env`. Read config through `relay.config.Settings`.
- Type everything. Keep modules small.
- Each phase ends with passing tests, an updated README, and one commit. Wait for the user's OK before each phase.
