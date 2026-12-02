"""Check that the local upstreams can reach the private probe target."""

import asyncio

import httpx
from sqlalchemy import or_, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from relay.models import ProxyEndpoint
from relay.models.base import utcnow
from relay.pool.endpoints import list_endpoints
from relay.pool.fixtures import FIXTURE_HEADER, PROBE_BODY, PROBE_URL


async def probe(name: str, url: str, timeout_s: float) -> bool:
    try:
        async with (
            asyncio.timeout(timeout_s),
            httpx.AsyncClient(proxy=url, trust_env=False) as client,
        ):
            response = await client.get(PROBE_URL)
    except (TimeoutError, ValueError, httpx.RequestError):
        return False
    return (
        response.status_code == 200
        and response.headers.get(FIXTURE_HEADER) == name
        and response.content == PROBE_BODY
    )


async def check_pool(
    sessions: async_sessionmaker[AsyncSession], timeout_s: float
) -> tuple[int, int]:
    checked_at = utcnow()
    async with sessions() as session:
        endpoints = await list_endpoints(session)

    results = await asyncio.gather(
        *(probe(endpoint.name, endpoint.url, timeout_s) for endpoint in endpoints)
    )

    async with sessions.begin() as session:
        for endpoint, healthy in zip(endpoints, results, strict=True):
            stmt = (
                update(ProxyEndpoint)
                .where(
                    ProxyEndpoint.name == endpoint.name,
                    ProxyEndpoint.url == endpoint.url,
                    or_(
                        ProxyEndpoint.checked_at.is_(None),
                        ProxyEndpoint.checked_at < checked_at,
                    ),
                )
                .values(checked_at=checked_at, is_healthy=healthy)
            )
            await session.execute(stmt)

    return sum(results), len(results)
