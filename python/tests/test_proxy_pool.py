"""The demo rotates through recently checked healthy proxies and skips the rest."""

from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from relay.models.base import utcnow
from relay.pool import health
from relay.pool.endpoints import list_endpoints, seed_fixtures, select_endpoint

MAX_AGE = timedelta(seconds=40)


async def test_seed_preserves_health_and_selection(db_session: AsyncSession) -> None:
    await seed_fixtures(db_session)
    first, _ = await list_endpoints(db_session)
    first.checked_at = utcnow()
    first.is_healthy = True
    first.selected_at = utcnow()
    await db_session.flush()
    selected_at = first.selected_at

    await seed_fixtures(db_session)
    db_session.expire_all()
    proxy_a, proxy_b = await list_endpoints(db_session)
    assert (proxy_a.name, proxy_b.name) == ("proxy-a", "proxy-b")
    assert proxy_a.is_healthy is True
    assert proxy_a.selected_at == selected_at


async def test_selection_rotates_and_excludes_unavailable_endpoints(
    db_session: AsyncSession,
) -> None:
    await seed_fixtures(db_session)
    proxy_a, proxy_b = await list_endpoints(db_session)
    assert await select_endpoint(db_session, MAX_AGE) is None

    for endpoint in (proxy_a, proxy_b):
        endpoint.is_healthy = True
        endpoint.checked_at = utcnow()
    assert await select_endpoint(db_session, MAX_AGE) is proxy_a
    assert await select_endpoint(db_session, MAX_AGE) is proxy_b
    assert await select_endpoint(db_session, MAX_AGE) is proxy_a

    proxy_a.is_healthy = False
    assert await select_endpoint(db_session, MAX_AGE) is proxy_b
    proxy_b.checked_at = utcnow() - MAX_AGE - timedelta(seconds=1)
    assert await select_endpoint(db_session, MAX_AGE) is None


async def test_checker_persists_success_and_failure(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def probe_fixture(name: str, url: str, timeout_s: float) -> bool:
        assert url == f"http://{name}:8080"
        assert timeout_s == 2
        return name == "proxy-a"

    monkeypatch.setattr(health, "probe", probe_fixture)
    async with engine.connect() as conn:
        outer = await conn.begin()
        sessions = async_sessionmaker(bind=conn, join_transaction_mode="create_savepoint")
        try:
            async with sessions.begin() as session:
                await seed_fixtures(session)
            assert await health.check_pool(sessions, timeout_s=2) == (1, 2)
            async with sessions() as session:
                proxy_a, proxy_b = await list_endpoints(session)
                assert proxy_a.is_healthy is True and proxy_a.checked_at is not None
                assert proxy_b.is_healthy is False and proxy_b.checked_at is not None
        finally:
            await outer.rollback()
