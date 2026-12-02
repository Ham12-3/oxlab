"""Render supplied assets in a disposable browser with no network connection."""

import asyncio
from contextlib import suppress

from fastapi import FastAPI
from playwright.async_api import Route, async_playwright
from playwright.async_api import TimeoutError as BrowserTimeout
from pydantic import BaseModel

app = FastAPI(docs_url=None, redoc_url=None)
slots = asyncio.Semaphore(2)
TEXT_LIMIT = 30_000


class Asset(BaseModel):
    content_type: str
    body: str


class Bundle(BaseModel):
    url: str
    html: str
    assets: dict[str, Asset]


class Rendered(BaseModel):
    text: str
    length: int


@app.post("/render")
async def render(bundle: Bundle) -> Rendered:
    async with asyncio.timeout(10), slots, async_playwright() as driver:
        browser = await driver.chromium.launch(executable_path="/usr/bin/chromium")
        try:
            context = await browser.new_context(
                offline=True, service_workers="block", accept_downloads=False
            )
            page = await context.new_page()

            async def supply(route: Route) -> None:
                req = route.request
                if req.method == "GET" and req.url == bundle.url and req.is_navigation_request():
                    await route.fulfill(content_type="text/html; charset=utf-8", body=bundle.html)
                elif req.method == "GET" and req.url in bundle.assets:
                    asset = bundle.assets[req.url]
                    await route.fulfill(content_type=asset.content_type, body=asset.body)
                else:
                    await route.abort()

            await context.route("**/*", supply)
            await page.goto(bundle.url, wait_until="load", timeout=4500)
            with suppress(BrowserTimeout):
                await page.wait_for_function(
                    "document.body && document.body.innerText.trim().length >= 240",
                    timeout=1800,
                )
            data = await page.evaluate(
                """limit => {
                const main = document.querySelector('main, [role=main], article');
                const text = (main?.innerText?.trim() || document.body.innerText.trim())
                    .replace(/\\n{3,}/g, '\\n\\n');
                return {text: text.slice(0, limit), length: text.length};
            }""",
                TEXT_LIMIT,
            )
            return Rendered.model_validate(data)
        finally:
            await browser.close()
