"""Seed, list and select upstream proxy endpoints."""

from datetime import datetime, timedelta

from sqlalchemy import Select, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from relay.models import ProxyEndpoint
from relay.models.base import utcnow
from relay.pool.fixtures import PORT, PROXY_NAMES


async def seed_fixtures(session: AsyncSession) -> None:
    rows = [{"name": name, "url": f"http://{name}:{PORT}"} for name in PROXY_NAMES]
    await session.execute(insert(ProxyEndpoint).values(rows).on_conflict_do_nothing())


async def list_endpoints(session: AsyncSession) -> list[ProxyEndpoint]:
    return list(await session.scalars(select(ProxyEndpoint).order_by(ProxyEndpoint.name)))


def _healthy_endpoints(max_age: timedelta) -> Select[ProxyEndpoint]:
    return select(ProxyEndpoint).where(
        ProxyEndpoint.is_healthy.is_(True), ProxyEndpoint.checked_at >= utcnow() - max_age
    )


async def get_healthy_endpoint(
    session: AsyncSession, name: str, max_age: timedelta
) -> ProxyEndpoint | None:
    stmt = _healthy_endpoints(max_age).where(ProxyEndpoint.name == name)
    return (await session.scalars(stmt)).one_or_none()


async def select_endpoint(session: AsyncSession, max_age: timedelta) -> ProxyEndpoint | None:
    """Select the least recently used healthy endpoint. Commit to record the selection."""
    stmt = (
        _healthy_endpoints(max_age)
        .order_by(ProxyEndpoint.selected_at.asc().nulls_first(), ProxyEndpoint.name)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    endpoint = await session.scalar(stmt)
    if endpoint is not None:
        endpoint.selected_at = utcnow()
        await session.flush()
    return endpoint


def health_status(endpoint: ProxyEndpoint, cutoff: datetime) -> str:
    if endpoint.checked_at is None:
        return "unchecked"
    if endpoint.checked_at < cutoff:
        return "stale"
    return "healthy" if endpoint.is_healthy else "unhealthy"
