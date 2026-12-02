# Relay

Relay is a learning project for building a proxy gateway and a web scraping API. The current
stack provides account management, API keys, and a local proxy pool demo. The planned scraper
will use the simulated target, the toscrape.com practice sites, and sites the owner adds.
CAPTCHA solving and personal data collection are outside the project scope.

## Status

| Phase | What | State |
|---|---|---|
| 1 | Repo layout, Docker Compose, Postgres, Redis, migrations, API key auth | Done |
| 2 | Proxy pool manager, health checker, fake upstream proxies, seed data | Done |
| 3 | Go gateway with username options, sticky sessions, byte metering | Next |
| 4a | target-sim, scrape API, jobs, credit ledger | |
| 4b | Workers, block detection, retries, robots.txt, politeness | |
| 5 | Playwright rendering and markdown output | |
| 6 | Parser registry and AI parser (Copilot) | |
| 7 | Dashboard | |
| 8 | MCP server, Prometheus and Grafana, load tests, architecture diagram | |

## Quick start

```bash
cp .env.example .env        # then change the passwords and RELAY_SECRET_KEY
docker compose up --build
```

On start, the `migrate` service runs the Alembic migrations, registers the two local proxy fixtures,
and creates the admin account from `RELAY_ADMIN_EMAIL` / `RELAY_ADMIN_PASSWORD` if it doesn't exist.
The API is on
http://localhost:8000 and its interactive docs are at http://localhost:8000/docs.

## Layout

```
docker-compose.yml   all services
python/              one uv project
  src/relay/         API, services, models, and local proxy pool
  migrations/        Alembic
  tests/
gateway/             Go proxy gateway (phase 3)
dashboard/           Next.js dashboard (phase 7)
infra/               Prometheus and Grafana config (phase 8)
```

## API so far

Account and key management endpoints use a signed, HTTP-only session cookie. `/v1/whoami` uses
an API key and demonstrates how future scraper endpoints will authenticate.

| Method | Path | Auth | What |
|---|---|---|---|
| GET | `/healthz` | none | Liveness |
| POST | `/v1/auth/login` | none | Log in, sets the `relay_session` cookie. 10 attempts/min per IP and email pair |
| POST | `/v1/auth/logout` | none | Clears the cookie |
| GET | `/v1/auth/me` | session | Current account |
| GET | `/v1/keys` | session | List your API keys (prefix only) |
| POST | `/v1/keys` | session | Create a key. The full key is returned once |
| PATCH | `/v1/keys/{id}` | session | Rename, change rate limit, toggle robots.txt |
| DELETE | `/v1/keys/{id}` | session | Revoke |
| GET | `/v1/admin/accounts` | admin | List accounts |
| POST | `/v1/admin/accounts` | admin | Create an account |
| GET | `/v1/whoami` | API key | Check a key. The scrape endpoints will use the same auth |

API keys look like `rk_<8-char prefix>_<43-char secret>`. Send one as
`Authorization: Bearer <key>` or `X-API-Key: <key>`. Only a SHA-256 hash and the prefix are stored.

Each key has a token-bucket rate limit in Redis (`rate_limit_per_minute`, which is also the burst
size). Responses carry `X-RateLimit-Limit` and `X-RateLimit-Remaining`. Over the limit you get
`429` with `Retry-After`.

```bash
# log in, create a key, call the API with it
curl -c jar -X POST localhost:8000/v1/auth/login -H 'content-type: application/json' \
  -d '{"email":"admin@example.com","password":"<your admin password>"}'
curl -b jar -X POST localhost:8000/v1/keys -H 'content-type: application/json' -d '{"name":"dev"}'
curl localhost:8000/v1/whoami -H "Authorization: Bearer rk_..."
```

## Try the local proxy pool

The checker sends an HTTP request through each mock proxy to the same local test service. It
records each result in Postgres. A selection uses the least recently selected healthy proxy with
a recent check. The two proxies have their own service names on a private Docker network. That
lets you see endpoint rotation inside Docker while using only local connections.

```bash
docker compose exec proxy-checker relay proxies check
docker compose exec proxy-checker relay proxies list
docker compose exec proxy-checker relay proxies next
docker compose exec proxy-checker relay proxies next
```

With both proxies healthy, the two selections should return different names. To see what happens
when one proxy goes down, run the following from the repository root.

```bash
docker compose stop proxy-a
docker compose exec proxy-checker relay proxies check
docker compose exec proxy-checker relay proxies list
docker compose exec proxy-checker relay proxies next
docker compose start proxy-a
docker compose exec proxy-checker relay proxies check
```

The manual check updates health immediately. The background checker also runs on its own about
every ten seconds by default. The `next` command records a selection and prints the proxy name.
The gateway and scrape API arrive in later phases.

## Development

Everything Python runs from `python/` with [uv](https://docs.astral.sh/uv/).

```bash
docker compose up -d postgres redis   # tests use the Compose Postgres on port 5433
cd python
uv sync
uv run pytest -q
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

Tests build a separate `relay_test` database from the Alembic migrations (upgrade, downgrade,
upgrade), check the models match the migrations, and roll back each test's transaction. Redis is
faked with fakeredis. Tests never call external services.

Other commands:

```bash
uv run alembic upgrade head                 # migrate (reads RELAY_DATABASE_URL)
uv run relay create-admin                   # create an admin interactively
uv run uvicorn relay.api.main:app --reload  # run the API on the host
```

## Configuration

All settings come from environment variables (see `.env.example`), read through
`relay.config.Settings`. Secrets only live in `.env`, which is git-ignored.
