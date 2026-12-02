"""Create, list, update, revoke and authenticate API keys."""

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from relay.models import ApiKey
from relay.models.base import utcnow
from relay.security.api_keys import generate_key, key_matches, parse_prefix

# Avoid a database write on every request: refresh last_used_at at most this often.
LAST_USED_GRANULARITY = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class CreatedKey:
    key: ApiKey
    plaintext: str


async def create_key(
    session: AsyncSession,
    *,
    account_id: uuid.UUID,
    name: str,
    rate_limit_per_minute: int,
    respect_robots_txt: bool = True,
) -> CreatedKey:
    generated = generate_key()
    key = ApiKey(
        account_id=account_id,
        name=name,
        prefix=generated.prefix,
        key_hash=generated.key_hash,
        rate_limit_per_minute=rate_limit_per_minute,
        respect_robots_txt=respect_robots_txt,
    )
    session.add(key)
    await session.flush()
    return CreatedKey(key=key, plaintext=generated.plaintext)


async def list_keys(session: AsyncSession, account_id: uuid.UUID) -> list[ApiKey]:
    stmt = select(ApiKey).where(ApiKey.account_id == account_id).order_by(ApiKey.created_at.desc())
    return list(await session.scalars(stmt))


async def get_owned_key(
    session: AsyncSession, account_id: uuid.UUID, key_id: uuid.UUID
) -> ApiKey | None:
    stmt = select(ApiKey).where(ApiKey.id == key_id, ApiKey.account_id == account_id)
    return await session.scalar(stmt)


def revoke(key: ApiKey) -> None:
    if key.revoked_at is None:
        key.revoked_at = utcnow()


async def authenticate_key(session: AsyncSession, plaintext: str) -> ApiKey | None:
    """Return the active key (with its account loaded) for a plaintext key, or None."""
    prefix = parse_prefix(plaintext)
    if prefix is None:
        return None
    stmt = select(ApiKey).where(ApiKey.prefix == prefix).options(joinedload(ApiKey.account))
    key = await session.scalar(stmt)
    if key is None or not key_matches(plaintext, key.key_hash):
        return None
    if key.revoked_at is not None or not key.account.is_active:
        return None
    now = utcnow()
    if key.last_used_at is None or now - key.last_used_at > LAST_USED_GRANULARITY:
        key.last_used_at = now
        await session.commit()
    return key
