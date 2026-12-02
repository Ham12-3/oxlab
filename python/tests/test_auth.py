from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import TEST_PASSWORD, AccountFactory, login


async def test_healthz(client: AsyncClient) -> None:
    resp = await client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_login_sets_http_only_cookie(
    client: AsyncClient, make_account: AccountFactory
) -> None:
    account = await make_account("Alice@Example.com")
    resp = await client.post(
        "/v1/auth/login", json={"email": "alice@example.com", "password": TEST_PASSWORD}
    )
    assert resp.status_code == 200
    assert resp.json()["email"] == "alice@example.com"
    assert "password_hash" not in resp.json()
    set_cookie = resp.headers["set-cookie"]
    assert "relay_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "samesite=lax" in set_cookie.lower()

    me = await client.get("/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["id"] == str(account.id)


async def test_wrong_password_and_unknown_email_look_the_same(
    client: AsyncClient, make_account: AccountFactory
) -> None:
    account = await make_account()
    wrong = await client.post("/v1/auth/login", json={"email": account.email, "password": "nope"})
    unknown = await client.post(
        "/v1/auth/login", json={"email": "ghost@example.com", "password": "nope"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


async def test_login_accepts_any_stored_email(
    client: AsyncClient, make_account: AccountFactory
) -> None:
    # The CLI can create accounts on reserved domains such as .local; they must still log in.
    await login(client, await make_account("admin@relay.local"))


async def test_me_requires_login(client: AsyncClient) -> None:
    assert (await client.get("/v1/auth/me")).status_code == 401


async def test_forged_cookie_is_rejected(client: AsyncClient) -> None:
    client.cookies.set("relay_session", "forged.value.here")
    assert (await client.get("/v1/auth/me")).status_code == 401


async def test_logout_clears_session(client: AsyncClient, make_account: AccountFactory) -> None:
    await login(client, await make_account())
    assert (await client.post("/v1/auth/logout")).status_code == 204
    assert (await client.get("/v1/auth/me")).status_code == 401


async def test_inactive_account_cannot_log_in_or_use_session(
    client: AsyncClient, make_account: AccountFactory, db_session: AsyncSession
) -> None:
    account = await make_account()
    await login(client, account)
    account.is_active = False
    await db_session.commit()
    assert (await client.get("/v1/auth/me")).status_code == 401
    resp = await client.post(
        "/v1/auth/login", json={"email": account.email, "password": TEST_PASSWORD}
    )
    assert resp.status_code == 401


async def test_login_is_rate_limited(client: AsyncClient, make_account: AccountFactory) -> None:
    account = await make_account()
    body = {"email": account.email, "password": "wrong"}
    codes = [(await client.post("/v1/auth/login", json=body)).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10
    assert codes[10] == 429
