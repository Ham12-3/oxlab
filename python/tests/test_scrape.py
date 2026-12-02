"""Scrape jobs, account isolation, and atomic credit charges."""

import asyncio
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from relay.models import Account, CreditEntry
from relay.scraper.fetch import BOOKS_URL, get_scrape_client
from relay.services.accounts import create_account
from relay.services.api_keys import create_key
from relay.services.credits import STARTING_CREDITS, credit_balance
from relay.services.jobs import InsufficientCreditsError, run_job
from target_sim.main import CATALOG
from target_sim.main import app as bookstore
from tests.conftest import AccountFactory


async def _api_key(db: AsyncSession, account: Account) -> dict[str, str]:
    key = await create_key(db, account_id=account.id, name="scrape", rate_limit_per_minute=60)
    await db.commit()
    return {"X-API-Key": key.plaintext}


async def _local_catalog() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=bookstore)) as client:
        yield client


async def test_scrape_saves_books_charges_once_and_scopes_jobs_to_account(
    api_app: FastAPI,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    make_account: AccountFactory,
) -> None:
    api_app.dependency_overrides[get_scrape_client] = _local_catalog
    account = await make_account()
    first_key = await _api_key(db_session, account)
    same_account_key = await _api_key(db_session, account)
    other_key = await _api_key(db_session, await make_account())
    payload = {"url": BOOKS_URL}

    assert (await client.post("/v1/scrape", json=payload)).status_code == 401
    bad_target = await client.post(
        "/v1/scrape", json={"url": BOOKS_URL + "?other=true"}, headers=first_key
    )
    assert bad_target.status_code == 422
    initial_credits = await client.get("/v1/credits", headers=first_key)
    assert initial_credits.json() == {"balance": STARTING_CREDITS}

    response = await client.post(
        "/v1/scrape", json=payload, headers={**first_key, "Idempotency-Key": "books-a"}
    )
    assert response.status_code == 201, response.text
    job = response.json()
    assert job["status"] == "succeeded"
    assert job["credits_charged"] == 1
    assert job["error"] is None
    assert job["books"] == [
        {"title": "The Clockmaker's Map", "price": "12.50", "currency": "GBP"},
        {"title": "Gardens & Glasshouses", "price": "8.00", "currency": "GBP"},
        {"title": "Night Trains", "price": "15.95", "currency": "GBP"},
    ]

    replay = await client.post(
        "/v1/scrape", json=payload, headers={**same_account_key, "Idempotency-Key": "books-a"}
    )
    assert replay.status_code == 200
    assert replay.json() == job
    assert (await client.get(response.headers["Location"], headers=same_account_key)).json() == job
    assert (await client.get("/v1/jobs", headers=first_key)).json() == [job]
    assert (await client.get(response.headers["Location"], headers=other_key)).status_code == 404
    assert (await client.get("/v1/jobs", headers=other_key)).json() == []
    assert (await client.get("/v1/credits", headers=same_account_key)).json() == {
        "balance": STARTING_CREDITS - 1
    }
    assert (await client.get("/v1/credits", headers=other_key)).json() == {
        "balance": STARTING_CREDITS
    }


@pytest.mark.parametrize(
    ("upstream", "code"),
    [
        (httpx.Response(302, headers={"Location": "/elsewhere"}), "target_unavailable"),
        (
            httpx.Response(200, text="<h1>Empty</h1>", headers={"Content-Type": "text/html"}),
            "invalid_catalog",
        ),
    ],
)
async def test_failed_scrapes_are_saved_without_a_charge(
    upstream: httpx.Response,
    code: str,
    api_app: FastAPI,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    make_account: AccountFactory,
) -> None:
    calls: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return upstream

    async def mock_target() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as upstream_client:
            yield upstream_client

    api_app.dependency_overrides[get_scrape_client] = mock_target
    headers = {**(await _api_key(db_session, await make_account())), "Idempotency-Key": "failed"}
    response = await client.post("/v1/scrape", json={"url": BOOKS_URL}, headers=headers)
    assert response.status_code == 201
    assert response.json()["status"] == "failed"
    assert response.json()["error"] == code
    assert response.json()["books"] is None
    assert response.json()["credits_charged"] == 0
    assert (await client.get("/v1/credits", headers=headers)).json() == {
        "balance": STARTING_CREDITS
    }
    retry = await client.post("/v1/scrape", json={"url": BOOKS_URL}, headers=headers)
    assert retry.status_code == 200 and retry.json() == response.json()
    assert calls == [BOOKS_URL]


async def test_concurrent_attempts_spend_the_last_credit_once(engine: AsyncEngine) -> None:
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions.begin() as db:
        account = await create_account(
            db, email=f"{uuid.uuid4()}@example.com", password="test-password"
        )
        db.add(CreditEntry(account_id=account.id, amount=1 - STARTING_CREDITS))

    fetching = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def respond(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        fetching.set()
        await release.wait()
        return httpx.Response(200, text=CATALOG, headers={"Content-Type": "text/html"})

    async def attempt(label: str) -> tuple[uuid.UUID, bool] | None:
        async with (
            sessions() as db,
            httpx.AsyncClient(transport=httpx.MockTransport(respond)) as upstream_client,
        ):
            try:
                job, created = await run_job(db, account.id, upstream_client, label)
            except InsufficientCreditsError:
                return None
            return job.id, created

    try:
        async with asyncio.timeout(5), asyncio.TaskGroup() as group:
            first = group.create_task(attempt("first"))
            await fetching.wait()
            replay = group.create_task(attempt("first"))
            second = group.create_task(attempt("second"))
            release.set()

        initial = first.result()
        assert initial is not None and initial[1] is True
        assert replay.result() == (initial[0], False)
        assert second.result() is None
        assert calls == 1
        async with sessions() as db:
            assert await credit_balance(db, account.id) == 0
    finally:
        async with sessions.begin() as db:
            await db.execute(delete(Account).where(Account.id == account.id))
