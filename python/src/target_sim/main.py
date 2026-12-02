"""Serve the test catalog as HTML, as a small bookstore would."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, PlainTextResponse

app = FastAPI(title="Relay Test Bookstore", openapi_url=None)
CATALOG = Path(__file__).with_name("books.html").read_text(encoding="utf-8")


@app.get("/books", response_class=HTMLResponse)
async def books() -> str:
    return CATALOG


@app.get("/robots.txt", response_class=PlainTextResponse)
async def robots() -> str:
    return "User-agent: *\nDisallow: /private\n"
