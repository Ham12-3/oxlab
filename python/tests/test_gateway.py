"""The gateway control interface shares key auth and persists per-key usage."""

from collections.abc import AsyncIterator

import pytest
from fakeredis import FakeAsyncRedis
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from relay.api.gateway import app
from relay.config import Settings, get_settings
from relay.db import get_session
from relay.models import ProxyEndpoint
from relay.models.base import utcnow
from relay.pool.endpoints import list_endpoints, seed_fixtures
from relay.pool.fixtures import PROBE_BODY
from relay.redis_client import get_redis
from relay.services.api_keys import CreatedKey, create_key
from tests.conftest import AccountFactory

CONTROL_HEADERS = {"X-Relay-Gateway-Token": "test-control-token"}


@pytest.fixture
async def control(
    db_session: AsyncSession, redis: FakeAsyncRedis, test_settings: Settings
) -> AsyncIterator[AsyncClient]:
    async def session() -> AsyncIterator[AsyncSession]:
        yield db_session

    settings = test_settings.model_copy(update={"gateway_token": SecretStr("test-control-token")})
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_redis] = lambda: redis
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://control"
        ) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


async def _create_key(
    db_session: AsyncSession, make_account: AccountFactory, per_minute: int = 60
) -> CreatedKey:
    account = await make_account()
    key = await create_key(
        db_session, account_id=account.id, name="gateway", rate_limit_per_minute=per_minute
    )
    await db_session.commit()
    return key


async def _healthy_proxies(db_session: AsyncSession) -> list[ProxyEndpoint]:
    await seed_fixtures(db_session)
    proxies = await list_endpoints(db_session)
    for proxy in proxies:
        proxy.is_healthy = True
        proxy.checked_at = utcnow()
    await db_session.commit()
    return proxies


async def test_allocation_requires_control_token_and_respects_key_limit(
    control: AsyncClient, db_session: AsyncSession, make_account: AccountFactory
) -> None:
    key = await _create_key(db_session, make_account, per_minute=2)
    await _healthy_proxies(db_session)
    assert (
        await control.post("/allocate", headers={"X-API-Key": key.plaintext}, json={})
    ).status_code == 403
    assert (await control.post("/allocate", headers=CONTROL_HEADERS, json={})).status_code == 401

    headers = {**CONTROL_HEADERS, "X-API-Key": key.plaintext}
    a = await control.post("/allocate", headers=headers, json={})
    b = await control.post("/allocate", headers=headers, json={})
    assert (a.status_code, b.status_code) == (200, 200)
    assert (a.json()["proxy_name"], b.json()["proxy_name"]) == ("proxy-a", "proxy-b")
    limited = await control.post("/allocate", headers=headers, json={})
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers


async def test_sticky_label_is_key_scoped_and_reassigned_on_failure(
    control: AsyncClient, db_session: AsyncSession, make_account: AccountFactory
) -> None:
    first = await _create_key(db_session, make_account)
    second = await _create_key(db_session, make_account)
    proxy_a, _ = await _healthy_proxies(db_session)

    async def selected(key: CreatedKey) -> str:
        response = await control.post(
            "/allocate",
            headers={**CONTROL_HEADERS, "X-API-Key": key.plaintext},
            json={"session_label": "demo"},
        )
        assert response.status_code == 200, response.text
        return str(response.json()["proxy_name"])

    assert await selected(first) == "proxy-a"
    assert await selected(second) == "proxy-b"
    assert await selected(first) == "proxy-a"
    proxy_a.is_healthy = False
    await db_session.commit()
    assert await selected(first) == "proxy-b"


async def test_only_control_can_record_usage_and_public_totals_are_per_key(
    control: AsyncClient,
    client: AsyncClient,
    db_session: AsyncSession,
    make_account: AccountFactory,
) -> None:
    first = await _create_key(db_session, make_account)
    second = await _create_key(db_session, make_account)
    transfer = {"key_id": str(first.key.id), "response_bytes": len(PROBE_BODY)}
    assert (await control.post("/transfers", json=transfer)).status_code == 403
    for _ in range(2):
        assert (
            await control.post("/transfers", headers=CONTROL_HEADERS, json=transfer)
        ).status_code == 204

    first_usage = await client.get("/v1/proxy/usage", headers={"X-API-Key": first.plaintext})
    second_usage = await client.get("/v1/proxy/usage", headers={"X-API-Key": second.plaintext})
    assert first_usage.json() == {"request_count": 2, "response_bytes": 2 * len(PROBE_BODY)}
    assert second_usage.json() == {"request_count": 0, "response_bytes": 0}
