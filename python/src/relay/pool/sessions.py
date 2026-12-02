"""Pin a gateway session to a healthy proxy for ten minutes of idle time."""

import uuid
from datetime import timedelta

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from relay.models import ProxyEndpoint
from relay.pool.endpoints import get_healthy_endpoint, select_endpoint

SESSION_TTL_S = 10 * 60


async def select_for_session(
    session: AsyncSession,
    redis: Redis,
    key_id: uuid.UUID,
    label: str,
    max_age: timedelta,
) -> ProxyEndpoint | None:
    redis_key = f"proxy-session:{key_id}:{label}"
    # Serialize allocations for this key and label until the database transaction ends.
    lock_id = func.hashtextextended(redis_key, 0)
    await session.execute(select(func.pg_advisory_xact_lock(lock_id)))
    pinned_name = await redis.get(redis_key)
    endpoint = None
    if isinstance(pinned_name, str):
        endpoint = await get_healthy_endpoint(session, pinned_name, max_age)
    if endpoint is None:
        endpoint = await select_endpoint(session, max_age)
    if endpoint is not None:
        await redis.set(redis_key, endpoint.name, ex=SESSION_TTL_S)
    return endpoint
