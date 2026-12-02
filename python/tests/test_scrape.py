"""API submissions, background job processing and credit safety."""

import asyncio
import time
import uuid

import httpx
import pytest
from fakeredis import FakeAsyncRedis
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from relay.models import Account, ApiKey, CreditEntry, ScrapeJob
from relay.models.base import utcnow
from relay.scraper import worker
from relay.scraper.fetch import BOOKS_URL, ROBOTS_URL
from relay.services.accounts import create_account
from relay.services.api_keys import create_key
from relay.services.credits import STARTING_CREDITS, credit_balances
from relay.services.jobs import InsufficientCreditsError, submit_job
from target_sim.main import CATALOG
from target_sim.main import app as bookstore
from tests.conftest import AccountFactory

ALLOWED_ROBOTS = httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
BOOKS = {"Content-Type": "text/html"}


async def _api_key(db: AsyncSession, account: Account) -> tuple[dict[str, str], ApiKey]:
    key = await create_key(db, account_id=account.id, name="scrape", rate_limit_per_minute=60)
    await db.commit()
    return {"X-API-Key": key.plaintext}, key.key


async def _work(
    db: AsyncSession, redis: FakeAsyncRedis, transport: httpx.AsyncBaseTransport
) -> None:
    async with httpx.AsyncClient(transport=transport) as upstream:
        assert await worker.work_once(db, redis, upstream)
    await db.commit()


async def test_queue_scrape_and_read_account_jobs(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    redis: FakeAsyncRedis,
    make_account: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(worker, "MIN_REQUEST_INTERVAL_MS", 1)
    account = await make_account()
    first_key, _ = await _api_key(db_session, account)
    same_account_key, _ = await _api_key(db_session, account)
    other_key, _ = await _api_key(db_session, await make_account())
    payload = {"url": BOOKS_URL}

    assert (await client.post("/v1/scrape", json=payload)).status_code == 401
    bad_target = await client.post(
        "/v1/scrape", json={"url": BOOKS_URL + "?other=true"}, headers=first_key
    )
    assert bad_target.status_code == 422

    response = await client.post(
        "/v1/scrape", json=payload, headers={**first_key, "Idempotency-Key": "books-a"}
    )
    assert response.status_code == 202, response.text
    location = response.headers["Location"]
    assert response.json()["status"] == "queued"
    assert response.json()["credits_charged"] == 0
    assert (await client.get("/v1/credits", headers=first_key)).json() == {
        "balance": STARTING_CREDITS,
        "available": STARTING_CREDITS - 1,
    }
    assert (await client.get(location, headers=other_key)).status_code == 404
    assert (await client.get("/v1/jobs", headers=other_key)).json() == []

    await _work(db_session, redis, httpx.ASGITransport(app=bookstore))
    job = (await client.get(location, headers=same_account_key)).json()
    assert job["status"] == "succeeded"
    assert job["attempts"] == 1
    assert job["credits_charged"] == 1
    assert job["books"] == [
        {"title": "The Clockmaker's Map", "price": "12.50", "currency": "GBP"},
        {"title": "Gardens & Glasshouses", "price": "8.00", "currency": "GBP"},
        {"title": "Night Trains", "price": "15.95", "currency": "GBP"},
    ]

    replay = await client.post(
        "/v1/scrape", json=payload, headers={**same_account_key, "Idempotency-Key": "books-a"}
    )
    assert replay.status_code == 200 and replay.json() == job
    assert (await client.get("/v1/jobs", headers=first_key)).json() == [job]
    assert (await client.get("/v1/credits", headers=first_key)).json() == {
        "balance": STARTING_CREDITS - 1,
        "available": STARTING_CREDITS - 1,
    }


@pytest.mark.parametrize(
    ("robots", "page", "status", "code"),
    [
        (
            httpx.Response(200, text="User-agent: Relay\nDisallow: /books\n"),
            None,
            "blocked",
            "robots_denied",
        ),
        (httpx.Response(404), None, "failed", "robots_unavailable"),
        (ALLOWED_ROBOTS, httpx.Response(403), "blocked", "access_denied"),
        (
            ALLOWED_ROBOTS,
            httpx.Response(429, headers={"Retry-After": "45"}),
            "blocked",
            "rate_limited",
        ),
        (
            ALLOWED_ROBOTS,
            httpx.Response(200, headers={"X-Relay-Sim-Block": "captcha"}),
            "blocked",
            "captcha",
        ),
        (
            ALLOWED_ROBOTS,
            httpx.Response(200, headers=BOOKS, text='<main data-relay-challenge="captcha">'),
            "blocked",
            "captcha",
        ),
        (
            ALLOWED_ROBOTS,
            httpx.Response(302, headers={"Location": "/elsewhere"}),
            "failed",
            "target_unavailable",
        ),
        (
            ALLOWED_ROBOTS,
            httpx.Response(200, text="<h1>Empty</h1>", headers=BOOKS),
            "failed",
            "invalid_catalog",
        ),
    ],
)
async def test_job_stops_without_a_charge(
    robots: httpx.Response,
    page: httpx.Response | None,
    status: str,
    code: str,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    redis: FakeAsyncRedis,
    make_account: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(worker, "MIN_REQUEST_INTERVAL_MS", 1)
    account = await make_account()
    headers, key = await _api_key(db_session, account)
    key.respect_robots_txt = False
    await db_session.commit()
    response = await client.post("/v1/scrape", json={"url": BOOKS_URL}, headers=headers)
    assert response.status_code == 202
    location = response.headers["Location"]
    calls: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if str(request.url) == ROBOTS_URL:
            return robots
        assert page is not None
        return page

    transport = httpx.MockTransport(respond)
    await _work(db_session, redis, transport)
    job = (await client.get(location, headers=headers)).json()
    assert job["status"] == status and job["error"] == code and job["attempts"] == 1
    assert await credit_balances(db_session, account.id) == (STARTING_CREDITS, STARTING_CREDITS)
    assert calls == ([ROBOTS_URL, BOOKS_URL] if page is not None else [ROBOTS_URL])
    if code == "rate_limited":
        assert 44_000 < await redis.pttl(worker.PACE_KEY) <= 45_000
        queued, _ = await submit_job(db_session, account.id, None)
        async with httpx.AsyncClient(transport=transport) as upstream:
            assert not await worker.work_once(db_session, redis, upstream)
        assert queued.attempts == 0


@pytest.mark.parametrize("success", [True, False])
async def test_transient_errors_retry_with_a_limit(
    success: bool,
    db_session: AsyncSession,
    redis: FakeAsyncRedis,
    make_account: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(worker, "MIN_REQUEST_INTERVAL_MS", 1)
    account = await make_account()
    job, _ = await submit_job(db_session, account.id, None)
    attempts = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        if str(request.url) == ROBOTS_URL:
            return ALLOWED_ROBOTS
        attempts += 1
        if success and attempts == 3:
            return httpx.Response(200, text=CATALOG, headers=BOOKS)
        return httpx.Response(503)

    transport = httpx.MockTransport(respond)
    for attempt in (1, 2):
        await _work(db_session, redis, transport)
        assert job.status == "queued" and job.attempts == attempt
        assert job.available_at is not None
        assert 2**attempt - 1 < (job.available_at - utcnow()).total_seconds() <= 2**attempt
        assert await credit_balances(db_session, account.id) == (
            STARTING_CREDITS,
            STARTING_CREDITS - 1,
        )
        await redis.delete(worker.PACE_KEY)
        await db_session.execute(
            update(ScrapeJob).where(ScrapeJob.id == job.id).values(available_at=utcnow())
        )
        await db_session.commit()

    await _work(db_session, redis, transport)
    assert attempts == job.attempts == 3
    assert job.status == ("succeeded" if success else "failed")
    remaining = STARTING_CREDITS - int(success)
    assert await credit_balances(db_session, account.id) == (remaining, remaining)


async def test_worker_spaces_requests_and_excludes_other_workers(
    engine: AsyncEngine,
    redis: FakeAsyncRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(worker, "MIN_REQUEST_INTERVAL_MS", 100)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        account = await create_account(
            db, email=f"{uuid.uuid4()}@example.com", password="test-password"
        )
        job, _ = await submit_job(db, account.id, None)

    checking_robots = asyncio.Event()
    finish_robots = asyncio.Event()
    requests: list[float] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        requests.append(time.monotonic())
        if str(request.url) == ROBOTS_URL:
            checking_robots.set()
            await finish_robots.wait()
            return ALLOWED_ROBOTS
        return httpx.Response(200, text=CATALOG, headers=BOOKS)

    async def attempt(upstream: httpx.AsyncClient) -> bool:
        async with sessions.begin() as db:
            return await worker.work_once(db, redis, upstream)

    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as upstream:
            async with asyncio.timeout(5), asyncio.TaskGroup() as group:
                handler = group.create_task(attempt(upstream))
                await checking_robots.wait()
                assert not await attempt(upstream)
                finish_robots.set()
            assert handler.result()
        assert len(requests) == 2
        assert requests[1] - requests[0] >= 0.09
        async with sessions() as db:
            finished = await db.get(ScrapeJob, job.id)
            assert (
                finished is not None and finished.status == "succeeded" and finished.attempts == 1
            )
    finally:
        async with sessions.begin() as db:
            await db.execute(delete(Account).where(Account.id == account.id))


async def test_concurrent_submissions_reserve_the_last_credit_once(engine: AsyncEngine) -> None:
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions.begin() as db:
        account = await create_account(
            db, email=f"{uuid.uuid4()}@example.com", password="test-password"
        )
        db.add(CreditEntry(account_id=account.id, amount=1 - STARTING_CREDITS))

    async def attempt(label: str) -> tuple[uuid.UUID, bool] | None:
        async with sessions() as db:
            try:
                job, created = await submit_job(db, account.id, label)
            except InsufficientCreditsError:
                return None
            return job.id, created

    try:
        first, second = await asyncio.gather(attempt("first"), attempt("second"))
        assert (first is None) != (second is None)
        winner, label = (first, "first") if first is not None else (second, "second")
        assert winner is not None and winner[1] is True
        assert await attempt(label) == (winner[0], False)
        async with sessions() as db:
            assert await credit_balances(db, account.id) == (1, 0)
    finally:
        async with sessions.begin() as db:
            await db.execute(delete(Account).where(Account.id == account.id))
