"""Render a fetched, local catalog with networking disabled."""

import asyncio

from playwright.async_api import async_playwright


async def render_catalog(html: str) -> str:
    async with asyncio.timeout(15), async_playwright() as driver:
        browser = await driver.chromium.launch(executable_path="/usr/bin/chromium")
        try:
            context = await browser.new_context(offline=True, service_workers="block")
            page = await context.new_page()
            await page.set_content(html, wait_until="load")
            return await page.content()
        finally:
            await browser.close()
