from httpx import AsyncClient

from tests.conftest import AccountFactory, login


async def test_non_admin_is_forbidden(client: AsyncClient, make_account: AccountFactory) -> None:
    await login(client, await make_account())
    assert (await client.get("/v1/admin/accounts")).status_code == 403
    resp = await client.post(
        "/v1/admin/accounts", json={"email": "x@example.com", "password": "long-enough-pw"}
    )
    assert resp.status_code == 403


async def test_admin_creates_and_lists_accounts(
    client: AsyncClient, make_account: AccountFactory
) -> None:
    await login(client, await make_account(is_admin=True))
    resp = await client.post(
        "/v1/admin/accounts", json={"email": "New@Example.com", "password": "long-enough-pw"}
    )
    assert resp.status_code == 201
    assert resp.json()["email"] == "new@example.com"
    assert resp.json()["is_admin"] is False

    emails = [a["email"] for a in (await client.get("/v1/admin/accounts")).json()]
    assert "new@example.com" in emails

    dup = await client.post(
        "/v1/admin/accounts", json={"email": "NEW@example.com", "password": "long-enough-pw"}
    )
    assert dup.status_code == 409


async def test_admin_password_policy(client: AsyncClient, make_account: AccountFactory) -> None:
    await login(client, await make_account(is_admin=True))
    resp = await client.post(
        "/v1/admin/accounts", json={"email": "short@example.com", "password": "short"}
    )
    assert resp.status_code == 422
