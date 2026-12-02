# Relay

Relay searches the wider web with Mwmbl and reads the text of a result you select.
The dashboard shows the source link, the provider's snippet and the Docker route used.
A separate bookstore demo exercises the local queue and credit ledger. The local proxy gateway has its own test target.

## Status

| Phase | What | State |
|---|---|---|
| 1 | Repo layout, Docker Compose, Postgres, Redis, migrations, API key auth | Done |
| 2 | Proxy pool manager, health checker, fake upstream proxies, seed data | Done |
| 3 | Go gateway with username options, sticky sessions, byte metering | Done |
| 4a | target-sim, scrape API, jobs, credit ledger | Done |
| 4b | Workers, block detection, retries, robots.txt, politeness | Done |
| 5 | Playwright rendering and markdown output | Done |
| 6 | Parser registry and AI parser (Copilot) | Done |
| 7 | Dashboard | Done |
| 8 | MCP server, Prometheus and Grafana, load tests, architecture diagram | Done |

## Quick start

```bash
cp .env.example .env        # then change the passwords and RELAY_SECRET_KEY
docker compose up --build
```

On start, the `migrate` service runs the Alembic migrations, registers the two local proxy fixtures,
and creates the admin account from `RELAY_ADMIN_EMAIL` / `RELAY_ADMIN_PASSWORD` if it doesn't exist.
The API is on http://localhost:8000 and its interactive docs are at http://localhost:8000/docs.
The local HTTP proxy gateway listens on `127.0.0.1:8081`.

## Search the wider web

1. Open the [dashboard](http://localhost:3000), sign in, enter a phrase, choose route A or B, and press **Search web**.
2. **Read up to 3 relevant pages together** is on by default. Relay selects matching results from distinct hosts, reads two at a time on the selected route, and tries up to five sources to find three readable pages. **Combined findings** shows an excerpt from each fetched page and lists any failures.
3. Select **View full extract** for text already retrieved, or **Scrape this page** for another result. Clear the checkbox before searching if you only want links and snippets.

Mwmbl’s free anonymous service works without a search key. Its published allowance is 1,000 requests per month and one per second per public IP. [Provider details](https://developer.mwmbl.org/)

Relay checks whether the first five Mwmbl results contain the main search terms. Weak or empty matches trigger a lookup through Exa on the selected Docker route. The dashboard names the provider whose results it displays. [Exa search](https://exa.ai/mcp)

For pages with scripts and fewer than 300 characters of body text, Relay fetches up to eight permitted scripts and stylesheets from the same site through the selected route. A separate network-isolated Chromium container opens the page with these resources. Relay reads the main content if present and labels browser-rendered text. If rendering adds no text, the dashboard shows available HTML text or the site’s description. Pages that require sign-in, third-party assets or additional API calls may return a partial extract.

To use Brave Search, set `RELAY_BRAVE_SEARCH_API_KEY` in `.env`. Run `docker compose up -d web-route-a web-route-b` after changing the provider key or proxies.

Both routes run in separate Docker containers. The displayed address is the private container IP. Both normally use the host’s public internet connection. To use distinct public IPs, set `RELAY_WEB_PROXY_A` and `RELAY_WEB_PROXY_B` to SOCKS5 URLs for proxies you control with different public exit addresses. Each configured proxy handles both the search request and the selected page fetch.

Web search uses your signed-in session. Each result selection belongs to your account and expires after 30 minutes. The page fetch reads public HTTPS HTML, checks robots.txt, and reports redirects, access refusals, oversized documents and unsupported content. It displays the extraction immediately. The [bookstore demo](http://localhost:3000/catalog) has its own API keys, credits and saved job history.

To alternate page reads, give each route a stable public IPv4 exit. For example, keep A on your host connection and put a SOCKS5 URL with a different fixed exit in `RELAY_WEB_PROXY_B` in the project’s private `.env`. An authenticated URL has the form `socks5://USERNAME:PASSWORD@HOST:PORT`. Percent-encode special characters in credentials. Apply the change with `docker compose up -d web-route-a web-route-b`.

Select **Alternate A and B for page reads**, then **Check both public IPs**. Each search verifies both exits before contacting the search provider. Search uses your chosen Docker route. The first newly requested page of that search gets A, the next B, then A again. Concurrent requests share the same counter. Repeat reads of a selection and its page assets stay on its assigned route. The worker checks its public IPv4 again before fetching the page. Matching exits, a changed address or a failed check stop that operation. The displayed address is what ipify observed; stable, destination-independent proxy exits are needed for websites to see those same addresses. [IP check service](https://www.ipify.org/)

## Layout

```
docker-compose.yml   all services
python/              one uv project
  src/relay/         API, services, models, and local proxy pool
  src/target_sim/    Local bookstore served as HTML
  migrations/        Alembic
  tests/
gateway/             Go HTTP proxy gateway and tests
dashboard/           Next.js dashboard (phase 7)
infra/               Prometheus and Grafana config (phase 8)
```

## API so far

Account and key management endpoints use a signed, HTTP-only session cookie. Scrape, job, and
usage endpoints use an API key.

| Method | Path | Auth | What |
|---|---|---|---|
| GET | `/healthz` | none | Liveness |
| POST | `/v1/auth/login` | none | Log in, sets the `relay_session` cookie. 10 attempts/min per IP and email pair |
| POST | `/v1/auth/logout` | none | Clears the cookie |
| GET | `/v1/auth/me` | session | Current account |
| GET | `/v1/keys` | session | List your API keys (prefix only) |
| POST | `/v1/keys` | session | Create a key. The full key is returned once |
| PATCH | `/v1/keys/{id}` | session | Rename, change the rate limit, or update saved key options |
| DELETE | `/v1/keys/{id}` | session | Revoke |
| GET | `/v1/admin/accounts` | admin | List accounts |
| POST | `/v1/admin/accounts` | admin | Create an account |
| GET | `/v1/whoami` | API key | Check a key |
| GET | `/v1/proxy/usage` | API key | Read the authenticated key's proxy request count and response bytes |
| POST | `/v1/scrape` | API key | Queue a scrape and return the job ID with HTTP `202` |
| GET | `/v1/jobs` | API key | List the account's recent jobs, newest first |
| GET | `/v1/jobs/{id}` | API key | Read a saved job from the account |
| GET | `/v1/credits` | API key | Read the account's credit balance and the amount available for new jobs |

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

## Send requests through the gateway

Use an API key from `POST /v1/keys` as the proxy password. In PowerShell, replace the placeholder
with that key and run the following from the repository root.

```powershell
$relayKey = '<your Relay API key>'
$relayTarget = 'http://proxy-test-target:8080/probe'
curl.exe -i --proxy http://127.0.0.1:8081 --proxy-user "relay:$relayKey" $relayTarget
curl.exe -i --proxy http://127.0.0.1:8081 --proxy-user "relay:$relayKey" $relayTarget
curl.exe -i --proxy http://127.0.0.1:8081 --proxy-user "relay-session-demo:$relayKey" $relayTarget
curl.exe -i --proxy http://127.0.0.1:8081 --proxy-user "relay-session-demo:$relayKey" $relayTarget
curl.exe -H "X-API-Key: $relayKey" http://localhost:8000/v1/proxy/usage
```

- `relay` selects the least recently selected healthy proxy. The `X-Relay-Proxy` response header
  shows which proxy handled each request.
- `relay-session-demo` pins requests from that API key to the same healthy proxy. Replace `demo`
  with a label of 1–32 letters, digits, underscores, or hyphens. The pin lasts for ten minutes after
  its last use and moves to a healthy proxy when the checker marks the pinned one unavailable.
- Each successful probe adds one request and 15 response body bytes to that key's totals. The four
  requests above add 60 bytes. Gateway requests share the API key's existing rate limit.

The gateway accepts HTTP GET for the single local probe URL. In this demo, the proxy names represent
two containers inside Docker.

## Scrape the test bookstore

`POST /v1/scrape` saves a job and returns HTTP `202` before making a request to the bookstore.
The `scrape-worker` service fetches `http://target-sim:8080/books` on Docker's private network,
extracts titles, prices, and currency from the HTML, and stores the result as JSON. Poll the
URL in the `Location` header or use the job ID. The job stays `queued` while it waits, runs, or
backs off before a retry. It finishes as `succeeded`, `failed`, or `blocked`.

```powershell
$relayKey = '<your Relay API key>'
$relayHeaders = @{ 'X-API-Key' = $relayKey }
$scrapeHeaders = @{ 'X-API-Key' = $relayKey; 'Idempotency-Key' = [guid]::NewGuid().ToString() }
$body = @{ url = 'http://target-sim:8080/books' } | ConvertTo-Json
$job = Invoke-RestMethod -Method Post -Uri http://localhost:8000/v1/scrape -Headers $scrapeHeaders -ContentType application/json -Body $body
for ($i = 0; $i -lt 30 -and $job.status -eq 'queued'; $i++) {
  Start-Sleep -Seconds 1
  $job = Invoke-RestMethod "http://localhost:8000/v1/jobs/$($job.id)" -Headers $relayHeaders
}
$job.status
$job.books
Invoke-RestMethod http://localhost:8000/v1/credits -Headers $relayHeaders
```

Accounts start with 10 demo credits. A queued job reserves one credit from `available`. A
successful job moves that reservation into a charge against `balance`. Failed or blocked jobs
release the reservation and save an error code. New submissions receive HTTP `402` when no
credits are available.

Reusing `Idempotency-Key` within an account returns the original job with its current status.
Use a new idempotency key to start a new job. API keys belonging to the same account share job
history and credits.

The worker checks `robots.txt` before every attempt and spaces requests to the bookstore at least
one second apart across workers. It always applies the robots policy for the simulated target.
Disallowed URLs, access denials, rate-limit responses, and the simulator's CAPTCHA markers stop
the job as `blocked`. Rate-limit responses also pause the queue for at least 30 seconds or longer
if the server requests it. Temporary connection or server errors get up to three attempts.
Postgres keeps pending jobs and retry times across worker restarts.

Set `render` to `true` in a scrape request to execute the bookstore’s inline script in offline Chromium and include its fourth book. Download successful results from `GET /v1/jobs/{id}/markdown` using the same API key.

The default parser is `catalog`. To enable `copilot`, configure `ANTHROPIC_API_KEY` and `RELAY_COPILOT_MODEL` in `.env` and recreate the API and worker. Selecting `copilot` sends local catalog HTML to Anthropic's Messages API and uses provider credits. `GET /v1/parsers` reports availability.

## Monitoring and integrations

Open the [Grafana overview](http://localhost:3001/d/relay-overview) to see stored jobs by status and healthy proxy counts. [Prometheus](http://localhost:9090) samples both every five seconds. Both interfaces bind to loopback. Grafana provides anonymous viewer access. Set `RELAY_GRAFANA_PASSWORD` before first startup to choose its administrator password.

The stdio MCP server exposes `scrape_books`, `get_job`, `list_jobs`, and `get_credits`. Configure your MCP client to launch `uv` with arguments `run --locked --directory <absolute integrations directory> python relay_mcp.py` and supply `RELAY_API_KEY` in its environment. The local API must be running on port 8000.

From the repository root, run the read-only load test with `uv run --locked --project integrations --group load locust -f loadtest/locustfile.py --headless -u 4 -r 2 -t 15s`. It checks API health and also lists jobs when `RELAY_API_KEY` is present. Authenticated reads count against that key's rate limit.

```mermaid
flowchart LR
  Dashboard --> API
  MCP --> API
  API --> Postgres
  API --> Redis
  Worker --> Postgres
  Worker --> Redis
  Worker --> Bookstore
  Worker --> Chromium
  Worker -->|Optional Copilot| Anthropic
  ProxyClient --> Gateway --> LocalProxies --> Probe
  Gateway --> Control --> Postgres
  Control --> Redis
  Checker --> LocalProxies
  Checker --> Postgres
  Grafana --> Prometheus --> Metrics --> Postgres
```

## Development

Everything Python runs from `python/` with [uv](https://docs.astral.sh/uv/).

```bash
docker compose up -d postgres redis   # tests use the Compose Postgres on port 5433
cd python
uv sync
uv run pytest -q
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

From `gateway/`, run `go test ./...` and `go vet ./...`.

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
