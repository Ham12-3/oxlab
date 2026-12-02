"""Add successful upstream transfers to per-key usage totals."""

import uuid

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from relay.models import ProxyUsage


async def record_transfer(session: AsyncSession, key_id: uuid.UUID, response_bytes: int) -> None:
    stmt = insert(ProxyUsage).values(key_id=key_id, request_count=1, response_bytes=response_bytes)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[ProxyUsage.key_id],
            set_={
                "request_count": ProxyUsage.request_count + stmt.excluded.request_count,
                "response_bytes": ProxyUsage.response_bytes + stmt.excluded.response_bytes,
            },
        )
    )
