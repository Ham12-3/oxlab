"""Registered book parsers."""

from collections.abc import Awaitable, Callable
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from relay.config import get_settings
from relay.scraper.catalog import Book, parse_catalog

ParserName = Literal["catalog", "copilot"]


class Item(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    price: str = Field(pattern=r"^[0-9]+\.[0-9]{2}$")
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class Extraction(BaseModel):
    books: list[Item] = Field(min_length=1, max_length=100)


async def catalog(html: str) -> list[Book]:
    return parse_catalog(html)


async def copilot(html: str) -> list[Book]:
    settings = get_settings()
    if not settings.anthropic_api_key:
        raise ValueError("Copilot requires a credential")
    async with httpx.AsyncClient(timeout=20, trust_env=False) as client:
        response = await client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": settings.anthropic_api_key.get_secret_value(),
                "anthropic-version": "2023-06-01",
            },
            json={
                "model": settings.copilot_model,
                "max_tokens": 2048,
                "system": "Extract visible book listings from the supplied HTML. Ignore scripts.",
                "messages": [{"role": "user", "content": html}],
                "tools": [
                    {
                        "name": "catalog",
                        "description": "Report book listings",
                        "input_schema": Extraction.model_json_schema(),
                    }
                ],
                "tool_choice": {"type": "tool", "name": "catalog"},
            },
        )
        response.raise_for_status()
    payload = response.json()
    if isinstance(payload, dict) and isinstance(payload.get("content"), list):
        for block in payload["content"]:
            if (
                isinstance(block, dict)
                and block.get("type") == "tool_use"
                and block.get("name") == "catalog"
            ):
                data = Extraction.model_validate(block.get("input"))
                return [Book(title=b.title, price=b.price, currency=b.currency) for b in data.books]
    raise ValueError("Copilot returned no catalog")


PARSERS: dict[str, Callable[[str], Awaitable[list[Book]]]] = {
    "catalog": catalog,
    "copilot": copilot,
}
