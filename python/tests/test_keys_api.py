from httpx import AsyncClient

from tests.conftest import AccountFactory, login


async def _create_key(client: AsyncClient, **body: object) -> dict[str, object]:
    resp = await client.post("/v1/keys", json={"name": "test", **body})
    assert resp.status_code == 201, resp.text
    data: dict[str, object] = resp.json()
    return data


async def test_keys_require_login(client: AsyncClient) -> None:
    assert (await client.get("/v1/keys")).status_code == 401
    assert (await client.post("/v1/keys", json={"name": "x"})).status_code == 401


async def test_create_shows_full_key_once(
    client: AsyncClient, make_account: AccountFactory
) -> None:
    await login(client, await make_account())
    created = await _create_key(client, name="ci")
    key = str(created["key"])
    assert key.startswith(f"rk_{created['prefix']}_")
    assert created["rate_limit_per_minute"] == 60  # account default from settings
    assert created["respect_robots_txt"] is True

    listed = (await client.get("/v1/keys")).json()
    assert len(listed) == 1
    assert listed[0]["prefix"] == created["prefix"]
    assert "key" not in listed[0]
    assert key not in str(listed)


async def test_new_key_authenticates(client: AsyncClient, make_account: AccountFactory) -> None:
    account = await make_account()
    await login(client, account)
    created = await _create_key(client, rate_limit_per_minute=7)

    resp = await client.get("/v1/whoami", headers={"Authorization": f"Bearer {created['key']}"})
    assert resp.status_code == 200
    assert resp.json()["account_id"] == str(account.id)
    assert resp.json()["key_prefix"] == created["prefix"]
    assert resp.headers["X-RateLimit-Limit"] == "7"


async def test_update_limits(client: AsyncClient, make_account: AccountFactory) -> None:
    await login(client, await make_account())
    created = await _create_key(client)
    resp = await client.patch(
        f"/v1/keys/{created['id']}",
        json={"rate_limit_per_minute": 500, "respect_robots_txt": False, "name": "renamed"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["rate_limit_per_minute"] == 500
    assert body["respect_robots_txt"] is False
    assert body["name"] == "renamed"


async def test_update_rejects_bad_limit(client: AsyncClient, make_account: AccountFactory) -> None:
    await login(client, await make_account())
    created = await _create_key(client)
    resp = await client.patch(f"/v1/keys/{created['id']}", json={"rate_limit_per_minute": 0})
    assert resp.status_code == 422


async def test_revoke_disables_key(client: AsyncClient, make_account: AccountFactory) -> None:
    await login(client, await make_account())
    created = await _create_key(client)
    headers = {"X-API-Key": str(created["key"])}
    assert (await client.get("/v1/whoami", headers=headers)).status_code == 200

    assert (await client.delete(f"/v1/keys/{created['id']}")).status_code == 204
    assert (await client.get("/v1/whoami", headers=headers)).status_code == 401

    listed = (await client.get("/v1/keys")).json()
    assert listed[0]["is_active"] is False
    assert listed[0]["revoked_at"] is not None

    patch = await client.patch(f"/v1/keys/{created['id']}", json={"name": "again"})
    assert patch.status_code == 409


async def test_cannot_touch_another_accounts_key(
    client: AsyncClient, make_account: AccountFactory
) -> None:
    await login(client, await make_account())
    created = await _create_key(client)

    await login(client, await make_account())
    assert (await client.get("/v1/keys")).json() == []
    assert (await client.delete(f"/v1/keys/{created['id']}")).status_code == 404
    patch = await client.patch(f"/v1/keys/{created['id']}", json={"name": "mine"})
    assert patch.status_code == 404
