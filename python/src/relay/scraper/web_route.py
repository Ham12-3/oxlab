"""Internal Docker route. Each instance owns its outbound network configuration."""

import asyncio
import ipaddress
import re
import secrets
from datetime import UTC, datetime
from html import unescape
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints

from relay.config import WebRouteSettings
from relay.scraper.exa import search_exa
from relay.scraper.web_page import public_url, scrape_page

Route = Literal["a", "b"]
Phrase = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
MWMBL_URL = "https://api.mwmbl.org/api/v2/search/"


class PhraseInput(BaseModel):
    phrase: Phrase


class PageInput(BaseModel):
    expected_ip: str | None = None
    url: str = Field(max_length=8192)


class Hit(BaseModel):
    title: str
    url: str
    snippet: str


class RouteInfo(BaseModel):
    route: Route
    container_ip: str
    upstream: bool
    search_configured: bool = True
    observed_ip: str | None = None
    provider: Literal["Mwmbl", "Brave Search", "Exa"]


class Found(BaseModel):
    network: RouteInfo
    hits: list[Hit]


class Page(BaseModel):
    network: RouteInfo
    fetched_at: datetime
    url: str
    title: str
    text: str
    text_source: Literal["body", "description", "rendered"] = "body"
    total_characters: int


def route_settings() -> WebRouteSettings:
    return WebRouteSettings()


Config = Annotated[WebRouteSettings, Depends(route_settings)]


def authenticate(config: Config, x_route_token: Annotated[str, Header()] = "") -> None:
    if not secrets.compare_digest(
        x_route_token.encode(), config.web_token.get_secret_value().encode()
    ):
        raise HTTPException(403, "Route access denied.")


app = FastAPI(dependencies=[Depends(authenticate)], docs_url=None, redoc_url=None)


def network(request: Request, config: Config) -> RouteInfo:
    return RouteInfo(
        route=config.web_route,
        container_ip=request.scope["server"][0],
        upstream=bool(config.web_proxy),
        provider="Brave Search" if config.brave_search_api_key else "Mwmbl",
    )


def outbound(config: WebRouteSettings) -> httpx.AsyncClient:
    proxy = config.web_proxy.get_secret_value() if config.web_proxy else None
    if proxy and not proxy.startswith("socks5://"):
        raise HTTPException(503, "Configure this route with a SOCKS5 proxy URL.")
    return httpx.AsyncClient(proxy=proxy, trust_env=False, timeout=8, follow_redirects=False)


@app.post("/status")
async def status(request: Request, config: Config) -> RouteInfo:
    return network(request, config)


async def observed_ip(client: httpx.AsyncClient, *, ipv4: bool) -> str:
    try:
        async with asyncio.timeout(12):
            response = await client.get(
                "https://api.ipify.org" if ipv4 else "https://api64.ipify.org"
            )
            response.raise_for_status()
            address = ipaddress.ip_address(response.text.strip())
            if not address.is_global or address.is_multicast or (ipv4 and address.version != 4):
                raise ValueError
    except (OSError, httpx.HTTPError, ValueError) as exc:
        raise HTTPException(
            502, "The public IP check could not reach ipify on this route."
        ) from exc
    return str(address)


@app.post("/public-ip")
async def public_ip(config: Config) -> dict[str, str]:
    async with outbound(config) as client:
        return {"route": config.web_route, "ip": await observed_ip(client, ipv4=False)}


@app.post("/public-ipv4")
async def public_ipv4(config: Config) -> dict[str, str]:
    async with outbound(config) as client:
        return {"route": config.web_route, "ip": await observed_ip(client, ipv4=True)}


async def search_provider(client: httpx.AsyncClient, phrase: str, key: str | None) -> list[Hit]:
    provider = "Brave Search" if key else "Mwmbl"
    if key:
        response = await client.get(
            BRAVE_URL,
            params={"q": phrase, "count": 10, "text_decorations": "false"},
            headers={"X-Subscription-Token": key, "Accept": "application/json"},
        )
    else:
        response = await client.get(MWMBL_URL, params={"q": phrase})
    if response.status_code == 429:
        raise HTTPException(429, f"{provider} has reached its request limit. Try again later.")
    if key and response.status_code in (401, 403):
        raise HTTPException(
            503, "Brave Search rejected the configured key. Check its subscription."
        )
    if response.status_code != 200:
        raise HTTPException(502, f"{provider} returned HTTP {response.status_code}.")
    try:
        payload = response.json()
        raw = payload.get("web", {}).get("results", []) if key else payload.get("results")
        if not isinstance(raw, list):
            raise ValueError
    except (ValueError, AttributeError) as exc:
        raise HTTPException(502, f"{provider} returned an unreadable search response.") from exc
    return normalized_hits(raw, "description" if key else "content")


def normalized_hits(raw: list[Any], snippet_field: str) -> list[Hit]:
    hits: list[Hit] = []
    seen: set[str] = set()
    for item in raw:
        if len(hits) == 10:
            break
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not isinstance(url, str) or len(url) > 8192:
            continue
        try:
            href = str(public_url(url))
        except HTTPException:
            continue
        if href in seen:
            continue
        seen.add(href)
        hits.append(
            Hit(
                url=href,
                title=unescape(str(item.get("title") or href))[:300],
                snippet=unescape(str(item.get(snippet_field) or ""))[:1200],
            )
        )
    return hits


def matches_query(phrase: str, hits: list[Hit]) -> bool:
    terms = set(re.findall(r"\w+", phrase.casefold())) - {
        "a",
        "an",
        "the",
        "of",
        "for",
        "and",
        "in",
        "to",
        "how",
        "what",
        "is",
        "find",
        "online",
    }
    if not terms:
        return bool(hits)
    for hit in hits[:5]:
        words = set(re.findall(r"\w+", f"{hit.title} {hit.url} {hit.snippet}".casefold()))
        if len(terms & words) * 3 >= len(terms) * 2:
            return True
    return False


@app.post("/search")
async def search(body: PhraseInput, request: Request, config: Config) -> Found:
    info = network(request, config)
    key = config.brave_search_api_key.get_secret_value() if config.brave_search_api_key else None
    try:
        async with asyncio.timeout(20), outbound(config) as client:
            hits = await search_provider(client, body.phrase, key)
            if not key and not matches_query(body.phrase, hits):
                try:
                    broader = normalized_hits(await search_exa(client, body.phrase), "content")
                except (HTTPException, httpx.HTTPError) as exc:
                    if not hits:
                        if isinstance(exc, HTTPException):
                            raise
                        raise HTTPException(502, "This route could not reach Exa.") from exc
                else:
                    if broader or not hits:
                        info.provider = "Exa"
                        hits = broader
    except (OSError, httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, f"This route could not reach {info.provider}.") from exc
    return Found(network=info, hits=hits)


@app.post("/scrape")
async def scrape(body: PageInput, request: Request, config: Config) -> Page:
    try:
        async with asyncio.timeout(20), outbound(config) as client:
            info = network(request, config)
            if body.expected_ip:
                info.observed_ip = await observed_ip(client, ipv4=True)
                if info.observed_ip != body.expected_ip:
                    raise HTTPException(
                        409,
                        "This route's public IP changed. Start a new search to verify both exits.",
                    )
            page = await scrape_page(client, body.url, ipv4_only=body.expected_ip is not None)
    except (OSError, httpx.HTTPError, ValueError, LookupError) as exc:
        raise HTTPException(502, "This route could not read the website.") from exc
    return Page(network=info, fetched_at=datetime.now(UTC), **page)
