"""Read a user-selected public HTTPS page from a validated, pinned address."""

import asyncio
import ipaddress
import socket
from html.parser import HTMLParser
from typing import Literal, TypedDict

import httpx
from fastapi import HTTPException
from protego import Protego

USER_AGENT = "Relay/1.0"
LIMIT = 1_048_576


def public_url(value: str) -> httpx.URL:
    try:
        url = httpx.URL(value)
        if (
            url.scheme == "https"
            and url.host
            and not url.userinfo
            and url.port in (None, 443)
            and "%" not in url.host
            and "\\" not in value
        ):
            return url.copy_with(fragment=None)
    except (ValueError, httpx.InvalidURL):
        pass
    raise HTTPException(422, "Select a public HTTPS link on the standard port.")


async def pinned_address(host: str) -> str:
    answers = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(item[4][0]) for item in answers]
    for addr in addresses:
        if (
            not addr.is_global
            or addr.is_multicast
            or (
                isinstance(addr, ipaddress.IPv6Address)
                and (addr not in ipaddress.IPv6Network("2000::/3") or addr.sixtofour or addr.teredo)
            )
        ):
            raise HTTPException(422, "This link does not resolve to a public website.")
    if not addresses:
        raise HTTPException(502, "The website address could not be resolved.")
    return str(next((addr for addr in addresses if addr.version == 4), addresses[0]))


class PageText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hidden = 0
        self.in_title = False
        self.title: list[str] = []
        self.words: list[str] = []
        self.descriptions: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript", "svg", "template", "head"}:
            self.hidden += 1
        if tag == "meta":
            fields = dict(attrs)
            name = (fields.get("name") or fields.get("property") or "").lower()
            value = " ".join((fields.get("content") or "").split())
            if name in ("description", "og:description") and value:
                self.descriptions.setdefault(name, value)
        if tag == "title":
            self.in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript", "svg", "template", "head"}:
            self.hidden = max(0, self.hidden - 1)
        if tag == "title":
            self.in_title = False

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title.append(data)
        elif not self.hidden:
            self.words.append(data)


async def document(client: httpx.AsyncClient, url: httpx.URL, address: str, *, robots: bool) -> str:
    host = url.raw_host.decode("ascii")
    async with client.stream(
        "GET",
        url.copy_with(host=address),
        headers={
            "Host": f"[{host}]" if ":" in host else host,
            "User-Agent": USER_AGENT,
            "Accept-Encoding": "identity",
        },
        extensions={"sni_hostname": host},
    ) as response:
        if robots and response.status_code in (404, 410):
            return ""
        if response.status_code != 200:
            if response.is_redirect:
                raise HTTPException(
                    422, "The website redirected this request. Select its final URL."
                )
            raise HTTPException(502, f"The website returned HTTP {response.status_code}.")
        media = response.headers.get("content-type", "").partition(";")[0].strip().lower()
        if robots and media != "text/plain":
            raise HTTPException(422, "The website did not return a readable robots.txt.")
        if not robots and media not in ("text/html", "application/xhtml+xml"):
            raise HTTPException(422, "This result is not an HTML page.")
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise HTTPException(422, "The website requires compressed downloads.")
        body = bytearray()
        async for chunk in response.aiter_bytes(16384):
            body.extend(chunk)
            if len(body) > LIMIT:
                raise HTTPException(422, "The document exceeds the 1 MiB download limit.")
        return body.decode(response.encoding or "utf-8", errors="replace")


class ExtractedPage(TypedDict):
    url: str
    title: str
    text: str
    text_source: Literal["body", "description"]


async def scrape_page(client: httpx.AsyncClient, value: str) -> ExtractedPage:
    url = public_url(value)
    address = await pinned_address(url.raw_host.decode("ascii"))
    rules = await document(client, url.copy_with(raw_path=b"/robots.txt"), address, robots=True)
    if not Protego.parse(rules).can_fetch(str(url), USER_AGENT):
        raise HTTPException(403, "This site's robots.txt disallows scraping this page.")
    html = await document(client, url, address, robots=False)
    parser = PageText()
    parser.feed(html)
    parser.close()
    title = " ".join(" ".join(parser.title).split())
    content = " ".join(" ".join(parser.words).split())
    if any(
        marker in (title + " " + content[:500]).lower()
        for marker in ("verify you are human", "just a moment...", "complete the captcha")
    ):
        raise HTTPException(403, "The website requested human verification.")
    if content:
        return {
            "url": str(url),
            "title": title[:300],
            "text": content[:6000],
            "text_source": "body",
        }
    description = parser.descriptions.get("description") or parser.descriptions.get(
        "og:description"
    )
    if description:
        return {
            "url": str(url),
            "title": title[:300],
            "text": description[:6000],
            "text_source": "description",
        }
    raise HTTPException(422, "This page returned no readable text or page description.")
