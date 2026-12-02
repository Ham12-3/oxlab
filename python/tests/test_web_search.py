"""Verify the search and extraction flow without calling external sites."""

import json
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from relay.api.routers import web
from relay.config import Settings, WebRouteSettings
from relay.scraper import web_page, web_route
from relay.scraper.render_service import Rendered
from tests.conftest import AccountFactory, login


async def test_search_and_select(
    client: httpx.AsyncClient,
    make_account: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
    test_settings: Settings,
) -> None:
    requests: list[str] = []
    config = WebRouteSettings(
        web_route="b",
        web_token=test_settings.secret_key,
        brave_search_api_key=SecretStr("provider-test"),
    )

    def internet(req: httpx.Request) -> httpx.Response:
        requests.append(req.url.path)
        if req.url.host == "api.search.brave.com":
            assert req.headers["X-Subscription-Token"] == "provider-test"
            assert req.url.params["q"] == "ocean currents"
            return httpx.Response(
                200,
                json={
                    "web": {
                        "results": [
                            {
                                "title": "The ocean",
                                "url": "https://ocean.example/p?q=x",
                                "description": "Search snippet",
                            },
                            {"url": "file:///tmp/example"},
                        ]
                    }
                },
            )
        assert req.url.host == "1.1.1.1" and req.headers["host"] == "ocean.example"
        assert req.extensions["sni_hostname"] == "ocean.example"
        assert "X-Subscription-Token" not in req.headers and "X-Route-Token" not in req.headers
        if req.url.path == "/robots.txt":
            assert not req.url.query
            return httpx.Response(200, text="User-agent: *\nDisallow: /private")
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            text="<title>Currents</title><p>Fetched page text</p><script>hidden</script>",
        )

    async def address(host: str) -> str:
        assert host == "ocean.example"
        return "1.1.1.1"

    async def local(
        settings: Settings, route: web_route.Route, action: str, data: dict[str, str]
    ) -> Any:
        assert route == "b"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=web_route.app), base_url="http://172.20.0.3"
        ) as internal:
            response = await internal.post(
                "/" + action,
                json=data,
                headers={"X-Route-Token": settings.secret_key.get_secret_value()},
            )
            assert response.is_success, response.text
            return response.json()

    monkeypatch.setattr(web, "call_route", local)
    monkeypatch.setitem(
        web_route.app.dependency_overrides, web_route.route_settings, lambda: config
    )
    monkeypatch.setattr(web_page, "pinned_address", address)
    monkeypatch.setattr(
        web_route, "outbound", lambda _: httpx.AsyncClient(transport=httpx.MockTransport(internet))
    )
    query = {"phrase": " ocean currents ", "route": "b"}
    assert (await client.post("/v1/web/search", json=query)).status_code == 401
    user = await make_account()
    await login(client, user)
    results = (await client.post("/v1/web/search", json=query)).json()
    assert len(results["hits"]) == 1 and len(requests) == 1
    hit = results["hits"][0]
    assert hit["snippet"] == "Search snippet"
    selected = {"selection": hit["selection"]}
    await login(client, await make_account())
    assert (await client.post("/v1/web/scrape", json=selected)).status_code == 404
    await login(client, user)
    page = (await client.post("/v1/web/scrape", json=selected)).json()
    assert page["text"] == "Fetched page text"
    assert page["network"]["container_ip"] == "172.20.0.3" and page["network"]["route"] == "b"
    assert len(requests) == 3


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "169.254.169.254", "::ffff:127.0.0.1"])
async def test_private_target_denied(host: str) -> None:
    with pytest.raises(HTTPException, match="public website"):
        await web_page.pinned_address(host)


async def test_robots_denial_stops_page_request(monkeypatch: pytest.MonkeyPatch) -> None:
    async def address(host: str) -> str:
        return "1.1.1.1"

    def internet(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/robots.txt"
        return httpx.Response(200, text="User-agent: *\nDisallow: /private")

    monkeypatch.setattr(web_page, "pinned_address", address)
    async with httpx.AsyncClient(transport=httpx.MockTransport(internet)) as client:
        with pytest.raises(HTTPException, match="disallows"):
            await web_page.scrape_page(client, "https://ocean.example/private")


async def test_key_free_search_and_internal_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    def internet(req: httpx.Request) -> httpx.Response:
        assert str(req.url.copy_with(query=None)) == web_route.MWMBL_URL
        assert dict(req.url.params) == {"q": "solar power"}
        assert "X-Subscription-Token" not in req.headers
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Solar power panels",
                        "content": "Convert sunlight",
                        "url": "https://energy.example/",
                    }
                ]
            },
        )

    monkeypatch.setattr(
        web_route, "outbound", lambda _: httpx.AsyncClient(transport=httpx.MockTransport(internet))
    )
    config = WebRouteSettings(web_route="a", web_token=SecretStr("test-route-token-1234"))
    monkeypatch.setitem(
        web_route.app.dependency_overrides, web_route.route_settings, lambda: config
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=web_route.app), base_url="http://route"
    ) as client:
        assert (await client.post("/status")).status_code == 403
        client.headers["X-Route-Token"] = config.web_token.get_secret_value()
        assert (await client.post("/status")).json()["provider"] == "Mwmbl"
        result = await client.post("/search", json={"phrase": "solar power"})
        assert result.status_code == 200
        assert result.json()["hits"][0]["snippet"] == "Convert sunlight"


@pytest.mark.parametrize(
    "weak_hits", [[], [{"title": "Weather", "url": "https://weather.test/", "content": "Forecast"}]]
)
async def test_low_relevance_then_description_only_page(
    monkeypatch: pytest.MonkeyPatch, weak_hits: list[dict[str, str]]
) -> None:
    config = WebRouteSettings(web_route="b", web_token=SecretStr("test-route-token-1234"))

    def internet(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.mwmbl.org":
            return httpx.Response(200, json={"results": weak_hits})
        if req.url.host == "mcp.exa.ai":
            assert json.loads(req.content)["params"]["arguments"]["query"] == "example online"
            text = (
                "Title: A project\nURL: https://product.example/\nHighlights:\n"
                "The search snippet.\n\nTitle: Another\nURL: https://other.example/\n"
                "Highlights:\nOther snippet."
            )
            data = {"id": 1, "result": {"content": [{"type": "text", "text": text}]}}
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text=f"event: message\ndata: {json.dumps(data)}\n\n",
            )
        assert req.headers["host"] == "product.example"
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text='<head><title>A project</title><meta name="description" '
            'content="From the live site."></head><body><div></div></body>',
        )

    async def address(host: str) -> str:
        assert host == "product.example"
        return "1.1.1.1"

    monkeypatch.setattr(web_page, "pinned_address", address)
    monkeypatch.setattr(
        web_route, "outbound", lambda _: httpx.AsyncClient(transport=httpx.MockTransport(internet))
    )
    monkeypatch.setitem(
        web_route.app.dependency_overrides, web_route.route_settings, lambda: config
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=web_route.app),
        base_url="http://route",
        headers={"X-Route-Token": config.web_token.get_secret_value()},
    ) as client:
        result = (await client.post("/search", json={"phrase": "example online"})).json()
        assert result["network"]["provider"] == "Exa"
        assert len(result["hits"]) == 2 and result["hits"][0]["snippet"] == "The search snippet."
        page = (await client.post("/scrape", json={"url": result["hits"][0]["url"]})).json()
        assert page["text_source"] == "description"
        assert page["text"] == "From the live site."


async def test_js_shell_prefers_rendered_text(monkeypatch: pytest.MonkeyPatch) -> None:
    rendered = Rendered(text="Content after JavaScript", length=24)
    monkeypatch.setattr(web_page, "pinned_address", AsyncMock(return_value="1.1.1.1"))
    render = AsyncMock(return_value=rendered)
    monkeypatch.setattr(web_page, "render_thin_page", render)

    def internet(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text='<title>Demo</title><meta name="description" content="Short description">'
            '<body>Loading...</body><script src="/app.js"></script>',
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(internet)) as client:
        result = await web_page.scrape_page(client, "https://demo.example/")
    render.assert_awaited_once()
    assert result["text_source"] == "rendered" and result["text"] == rendered.text
    assert result["total_characters"] == len(result["text"])
