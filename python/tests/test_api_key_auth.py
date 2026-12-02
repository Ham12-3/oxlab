from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from relay.models import ApiKey
from relay.security.api_keys import generate_key, parse_prefix
from relay.services.api_keys import authenticate_key, create_key
from tests.conftest import AccountFactory


async def _key(db: AsyncSession, make_account: AccountFactory, per_minute: int = 60) -> str:
    account = await make_account()
    created = await create_key(
        db, account_id=account.id, name="k", rate_limit_per_minute=per_minute
    )
    await db.commit()
    return created.plaintext


async def test_missing_key(client: AsyncClient) -> None:
    resp = await client.get("/v1/whoami")
    assert resp.status_code == 401
    assert resp.headers["WWW-Authenticate"] == "Bearer"


async def test_malformed_and_unknown_keys(client: AsyncClient) -> None:
    for value in ["Bearer nope", "Basic abc", f"Bearer {generate_key().plaintext}"]:
        resp = await client.get("/v1/whoami", headers={"Authorization": value})
        assert resp.status_code == 401, value


async def test_right_prefix_wrong_secret(
    client: AsyncClient, db_session: AsyncSession, make_account: AccountFactory
) -> None:
    key = await _key(db_session, make_account)
    forged = key[:-4] + ("aaaa" if not key.endswith("aaaa") else "bbbb")
    resp = await client.get("/v1/whoami", headers={"X-API-Key": forged})
    assert resp.status_code == 401


async def test_inactive_account_key_is_rejected(
    client: AsyncClient, db_session: AsyncSession, make_account: AccountFactory
) -> None:
    key = await _key(db_session, make_account)
    api_key = await authenticate_key(db_session, key)
    assert api_key is not None
    api_key.account.is_active = False
    await db_session.commit()
    assert (await client.get("/v1/whoami", headers={"X-API-Key": key})).status_code == 401


async def test_rate_limit_returns_429_with_retry_after(
    client: AsyncClient, db_session: AsyncSession, make_account: AccountFactory
) -> None:
    key = await _key(db_session, make_account, per_minute=3)
    headers = {"Authorization": f"Bearer {key}"}
    responses = [await client.get("/v1/whoami", headers=headers) for _ in range(4)]
    assert [r.status_code for r in responses] == [200, 200, 200, 429]
    assert [r.headers["X-RateLimit-Remaining"] for r in responses] == ["2", "1", "0", "0"]
    assert int(responses[3].headers["Retry-After"]) > 0


async def test_last_used_at_is_recorded(
    client: AsyncClient, db_session: AsyncSession, make_account: AccountFactory
) -> None:
    key = await _key(db_session, make_account)
    assert (await client.get("/v1/whoami", headers={"X-API-Key": key})).status_code == 200
    api_key = await db_session.scalar(select(ApiKey).where(ApiKey.prefix == parse_prefix(key)))
    assert api_key is not None and api_key.last_used_at is not None
