"""Account-bound selections keep search and extraction on the same Docker route."""

import asyncio
import json
from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from relay.api.deps import CurrentAccount, RedisDep, SettingsDep
from relay.config import Settings
from relay.ratelimit.token_bucket import TokenBucket
from relay.scraper.web_route import Found, Hit, Page, PhraseInput, Route, RouteInfo

router = APIRouter(prefix="/v1/web", tags=["web search"])
SELECTION_TTL = 1800
ROUTE_HOSTS = {"a": "web-route-a", "b": "web-route-b"}


class Query(PhraseInput):
    alternate: bool = False
    route: Route = "a"


class Choice(BaseModel):
    selection: UUID


class Selectable(Hit):
    selection: UUID


class Results(BaseModel):
    network: RouteInfo
    hits: list[Selectable]


async def call_route(settings: Settings, route: Route, action: str, data: dict[str, str]) -> Any:
    token = settings.web_token or settings.secret_key
    async with httpx.AsyncClient(trust_env=False, timeout=24) as client:
        try:
            response = await client.post(
                f"http://{ROUTE_HOSTS[route]}:8003/{action}",
                json=data,
                headers={"X-Route-Token": token.get_secret_value()},
            )
        except httpx.HTTPError as exc:
            raise HTTPException(503, f"Docker route {route.upper()} is unavailable.") from exc
    if response.status_code != 200:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = None
        raise HTTPException(
            response.status_code, detail if isinstance(detail, str) else "Route request failed."
        )
    return response.json()


@router.get("/status")
async def status(route: Route, account: CurrentAccount, settings: SettingsDep) -> RouteInfo:
    return RouteInfo.model_validate(await call_route(settings, route, "status", {}))


@router.post("/public-ip")
async def public_ip(
    route: Route,
    account: CurrentAccount,
    settings: SettingsDep,
    redis: RedisDep,
    ipv4: bool = False,
) -> dict[str, str]:
    if not (await TokenBucket(redis).take(f"web:ip:{account.id}", 10)).allowed:
        raise HTTPException(429, "Please wait before checking this route again.")
    observed = await call_route(settings, route, "public-ipv4" if ipv4 else "public-ip", {})
    return {"route": route, "ip": observed["ip"]}


@router.post("/search")
async def search(
    body: Query, account: CurrentAccount, settings: SettingsDep, redis: RedisDep
) -> Results:
    if not (await TokenBucket(redis).take(f"web:search:{account.id}", 10)).allowed:
        raise HTTPException(429, "Please wait before searching again.")
    exits = None
    if body.alternate:
        a, b = await asyncio.gather(
            call_route(settings, "a", "public-ipv4", {}),
            call_route(settings, "b", "public-ipv4", {}),
        )
        if a["ip"] == b["ip"]:
            raise HTTPException(
                409,
                "Both routes have the same public IPv4 address. "
                "Configure a distinct SOCKS5 exit for one route, or turn off alternating routes.",
            )
        exits = {"a": a["ip"], "b": b["ip"]}
    rotation_id = str(uuid4())
    found = Found.model_validate(
        await call_route(settings, body.route, "search", {"phrase": body.phrase})
    )
    hits = []
    async with redis.pipeline() as pipe:
        for hit in found.hits:
            selection = uuid4()
            pipe.set(
                f"web:hit:{account.id}:{selection}",
                json.dumps(
                    [body.route, hit.url, rotation_id, exits] if exits else [body.route, hit.url]
                ),
                ex=SELECTION_TTL,
            )
            hits.append(Selectable(**hit.model_dump(), selection=selection))
        await pipe.execute()
    return Results(network=found.network, hits=hits)


@router.post("/scrape")
async def scrape(
    body: Choice, account: CurrentAccount, settings: SettingsDep, redis: RedisDep
) -> Page:
    entry = await redis.get(f"web:hit:{account.id}:{body.selection}")
    if entry is None:
        raise HTTPException(404, "This selection has expired. Run the search again.")
    route, url, *rotation = json.loads(entry)
    if not (await TokenBucket(redis).take(f"web:scrape:{account.id}", 10)).allowed:
        raise HTTPException(429, "Please wait before scraping another page.")
    host = httpx.URL(url).host
    if not await redis.set(f"web:host:{host}", "1", nx=True, ex=5):
        raise HTTPException(429, "This site was just requested. Wait a few seconds and try again.")
    payload = {"url": url}
    if rotation:
        rotation_id, exits = rotation
        # Allocate in request order. Re-reading a selection keeps its assignment.
        assign = redis.register_script("""
            local existing = redis.call('HGET', KEYS[1], ARGV[1])
            if existing then return existing end
            local n = redis.call('HINCRBY', KEYS[1], 'count', 1)
            local route = (n % 2 == 1) and 'a' or 'b'
            redis.call('HSET', KEYS[1], ARGV[1], route)
            redis.call('EXPIRE', KEYS[1], ARGV[2])
            return route
        """)
        route = await assign(
            keys=[f"web:rotation:{account.id}:{rotation_id}"],
            args=[str(body.selection), SELECTION_TTL],
        )
        payload["expected_ip"] = exits[route]
    return Page.model_validate(await call_route(settings, route, "scrape", payload))
