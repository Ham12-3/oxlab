"""Check distinct-exit routing using simulated external addresses."""

import asyncio
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fakeredis import FakeAsyncRedis
from fastapi import HTTPException
from pydantic import SecretStr
from starlette.requests import Request

from relay.api.routers import web
from relay.config import Settings, WebRouteSettings
from relay.scraper import web_route
from tests.conftest import AccountFactory, login


async def test_verified_alternation(
    client: httpx.AsyncClient,
    make_account: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
    redis: FakeAsyncRedis,
) -> None:
    exits = {"a": "1.1.1.1", "b": "1.1.1.1"}
    reads: list[tuple[str, str]] = []
    searches = []

    async def local(
        settings: Settings, route: web_route.Route, action: str, data: dict[str, str]
    ) -> Any:
        if action == "public-ipv4":
            return {"route": route, "ip": exits[route]}
        network = {
            "route": route,
            "container_ip": "172.20.0.2",
            "upstream": True,
            "provider": "Mwmbl",
        }
        if action == "search":
            searches.append(route)
            return {
                "network": network,
                "hits": [
                    {
                        "title": "Tides",
                        "url": f"https://site{i}.example/",
                        "snippet": "Ocean currents",
                    }
                    for i in range(4)
                ],
            }
        assert data["expected_ip"] == exits[route]
        reads.append((data["url"], route))
        return {
            "url": data["url"],
            "network": dict(network, observed_ip=exits[route]),
            "text": "ocean",
            "total_characters": 5,
            "title": "Tides",
            "fetched_at": "2026-01-01T00:00:00Z",
        }

    monkeypatch.setattr(web, "call_route", local)
    await login(client, await make_account())
    query = {"phrase": "tides", "route": "b", "alternate": True}
    assert (await client.post("/v1/web/search", json=query)).status_code == 409
    assert not searches and not reads
    exits["b"] = "8.8.8.8"
    response = await client.post("/v1/web/search", json=query)
    assert response.status_code == 200 and searches == ["b"]
    hits = response.json()["hits"]

    async def read(index: int) -> httpx.Response:
        return await client.post("/v1/web/scrape", json={"selection": hits[index]["selection"]})

    # The order pages are opened differs from their search ranking.
    assert (await read(2)).json()["network"]["route"] == "a"
    assert (await read(0)).json()["network"]["route"] == "b"
    pair = await asyncio.gather(read(3), read(1))
    assert sorted(r.json()["network"]["route"] for r in pair) == ["a", "b"]
    assert [route for _, route in reads[:2]] == ["a", "b"]
    assert len({url for url, _ in reads}) == 4
    # Expire the simulated site cooldown before reading the second selection again.
    await redis.delete("web:host:site0.example")
    assert (await read(0)).json()["network"]["route"] == "b"


async def test_changed_exit_stops_before_page_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(web_route, "observed_ip", AsyncMock(return_value="8.8.8.8"))
    fetch = AsyncMock()
    monkeypatch.setattr(web_route, "scrape_page", fetch)
    with pytest.raises(HTTPException, match="public IP changed"):
        await web_route.scrape(
            web_route.PageInput(url="https://example.org", expected_ip="1.1.1.1"),
            Request({"type": "http", "server": ("172.20.0.2", 8003)}),
            WebRouteSettings(web_route="a", web_token=SecretStr("test-route-token-1234")),
        )
    fetch.assert_not_awaited()
