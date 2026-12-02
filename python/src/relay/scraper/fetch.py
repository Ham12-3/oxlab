"""Fetch the one catalog supported by this phase."""

import asyncio
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Literal

import httpx
from playwright.async_api import Error as BrowserError

from relay.scraper.browser import render_catalog
from relay.scraper.catalog import Book
from relay.scraper.parsers import PARSERS

BOOKS_URL = "http://target-sim:8080/books"
ROBOTS_URL = "http://target-sim:8080/robots.txt"
USER_AGENT = "Relay"
MAX_HTML_BYTES = 128 * 1024
TIMEOUT_S = 3.0
ScrapeErrorCode = Literal[
    "target_unavailable",
    "invalid_catalog",
    "render_failed",
    "parser_failed",
    "robots_unavailable",
    "robots_denied",
    "rate_limited",
    "access_denied",
    "captcha",
]


class ScrapeError(Exception):
    def __init__(
        self,
        code: ScrapeErrorCode,
        *,
        retryable: bool = False,
        blocked: bool = False,
        cooldown_seconds: float = 0,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.blocked = blocked
        self.cooldown_seconds = cooldown_seconds


def scrape_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        trust_env=False, timeout=TIMEOUT_S, headers={"User-Agent": f"{USER_AGENT}/0.1"}
    )


def _retry_after(value: str) -> float:
    value = value.strip()
    if value.isascii() and value.isdecimal():
        digits = value.lstrip("0") or "0"
        return float(int(digits)) if len(digits) <= 9 else 1_000_000_000
    try:
        date = parsedate_to_datetime(value)
    except (ValueError, OverflowError):
        return 0
    if date.tzinfo is None:
        date = date.replace(tzinfo=UTC)
    return max(0, (date - datetime.now(UTC)).total_seconds())


def _check_response(
    response: httpx.Response,
    unavailable: ScrapeErrorCode,
    content_type: str,
    invalid: ScrapeErrorCode,
) -> None:
    status = response.status_code
    if response.headers.get("X-Relay-Sim-Block") == "captcha":
        raise ScrapeError("captcha", blocked=True)
    if status == 429:
        cooldown = max(30, _retry_after(response.headers.get("Retry-After", "")))
        raise ScrapeError("rate_limited", blocked=True, cooldown_seconds=cooldown)
    if status in (401, 403):
        raise ScrapeError("access_denied", blocked=True)
    if status != 200:
        cooldown = _retry_after(response.headers.get("Retry-After", "")) if status == 503 else 0
        raise ScrapeError(
            unavailable, retryable=status in (408, 500, 502, 503, 504), cooldown_seconds=cooldown
        )
    actual = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
    if actual != content_type:
        raise ScrapeError(invalid)


async def _read_document(
    client: httpx.AsyncClient,
    url: str,
    content_type: str,
    unavailable: ScrapeErrorCode,
    invalid: ScrapeErrorCode,
) -> str:
    body = bytearray()
    try:
        async with (
            asyncio.timeout(TIMEOUT_S),
            client.stream("GET", url, follow_redirects=False) as response,
        ):
            _check_response(response, unavailable, content_type, invalid)
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > MAX_HTML_BYTES:
                    raise ScrapeError(invalid)
                body.extend(chunk)
    except (TimeoutError, httpx.HTTPError) as exc:
        raise ScrapeError(unavailable, retryable=True) from exc

    try:
        return body.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ScrapeError(invalid) from exc


async def fetch_robots(client: httpx.AsyncClient) -> str:
    return await _read_document(
        client, ROBOTS_URL, "text/plain", "robots_unavailable", "robots_unavailable"
    )


async def fetch_books(
    client: httpx.AsyncClient, render: bool = False, parser: str = "catalog"
) -> list[Book]:
    html = await _read_document(
        client, BOOKS_URL, "text/html", "target_unavailable", "invalid_catalog"
    )
    if render and 'data-relay-challenge="captcha"' not in html:
        try:
            html = await render_catalog(html)
        except (TimeoutError, BrowserError) as exc:
            raise ScrapeError("render_failed") from exc
    if 'data-relay-challenge="captcha"' in html:
        raise ScrapeError("captcha", blocked=True)

    try:
        return await PARSERS[parser](html)
    except httpx.HTTPError as exc:
        raise ScrapeError("parser_failed") from exc
    except ValueError as exc:
        raise ScrapeError("invalid_catalog") from exc
