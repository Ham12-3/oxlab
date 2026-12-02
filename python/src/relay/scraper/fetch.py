"""Fetch the one catalog supported by this phase."""

import asyncio
from collections.abc import AsyncIterator
from typing import Literal

import httpx

from relay.scraper.catalog import Book, parse_catalog

BOOKS_URL = "http://target-sim:8080/books"
MAX_HTML_BYTES = 128 * 1024
TIMEOUT_S = 3.0
ScrapeErrorCode = Literal["target_unavailable", "invalid_catalog"]


class ScrapeError(Exception):
    def __init__(self, code: ScrapeErrorCode) -> None:
        super().__init__(code)
        self.code = code


async def get_scrape_client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(trust_env=False, timeout=TIMEOUT_S) as client:
        yield client


async def fetch_books(client: httpx.AsyncClient) -> list[Book]:
    body = bytearray()
    try:
        async with (
            asyncio.timeout(TIMEOUT_S),
            client.stream("GET", BOOKS_URL, follow_redirects=False) as response,
        ):
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0]
            if content_type.strip().lower() != "text/html":
                raise ScrapeError("invalid_catalog")
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > MAX_HTML_BYTES:
                    raise ScrapeError("invalid_catalog")
                body.extend(chunk)
    except (TimeoutError, httpx.HTTPError) as exc:
        raise ScrapeError("target_unavailable") from exc

    try:
        return parse_catalog(body.decode("utf-8"))
    except ValueError as exc:
        raise ScrapeError("invalid_catalog") from exc
