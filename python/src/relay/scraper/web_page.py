"""Read a user-selected public HTTPS page from a validated, pinned address."""

import asyncio
import ipaddress
import socket
from html.parser import HTMLParser
from pathlib import Path
from typing import Literal, TypedDict

import httpx
from fastapi import HTTPException
from protego import Protego

from relay.scraper.render_service import TEXT_LIMIT, Rendered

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
        self.has_scripts = False
        self.assets: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript", "svg", "template", "head"}:
            self.hidden += 1
        fields = dict(attrs)
        if tag == "script" and (fields.get("type") or "").lower() in {
            "",
            "module",
            "text/javascript",
            "application/javascript",
        }:
            self.has_scripts = True
            if src := fields.get("src"):
                self.assets[src] = "script"
        if tag == "link" and (href := fields.get("href")):
            rel = (fields.get("rel") or "").lower().split()
            if "stylesheet" in rel:
                self.assets[href] = "style"
            elif "modulepreload" in rel:
                self.assets[href] = "script"
        if tag == "meta":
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


async def document(
    client: httpx.AsyncClient,
    url: httpx.URL,
    address: str,
    *,
    robots: bool = False,
    asset: str | None = None,
) -> str:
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
        if asset and response.status_code in (404, 410):
            raise HTTPException(422, "The page asset is missing.")
        if response.status_code != 200:
            if response.is_redirect:
                raise HTTPException(
                    422, "The website redirected this request. Select its final URL."
                )
            raise HTTPException(502, f"The website returned HTTP {response.status_code}.")
        media = response.headers.get("content-type", "").partition(";")[0].strip().lower()
        if robots and media != "text/plain":
            raise HTTPException(422, "The website did not return a readable robots.txt.")
        if asset:
            allowed = (
                ("text/css",)
                if asset == "style"
                else ("text/javascript", "application/javascript", "application/x-javascript")
            )
            if media not in allowed:
                raise HTTPException(422, "This resource has an unexpected content type.")
        elif not robots and media not in ("text/html", "application/xhtml+xml"):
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
    text_source: Literal["body", "description", "rendered"]
    total_characters: int


async def render_thin_page(
    client: httpx.AsyncClient,
    url: httpx.URL,
    address: str,
    policy: Protego,
    parser: PageText,
    html: str,
) -> Rendered | None:
    socket_path = Path("/run/relay-render/worker.sock")
    if not await asyncio.to_thread(socket_path.is_socket):
        return None
    assets: dict[str, dict[str, str]] = {}
    attempts = 0
    for ref, kind in parser.assets.items():
        try:
            asset_url = public_url(str(url.join(ref)))
        except (HTTPException, httpx.InvalidURL):
            continue
        if asset_url.host != url.host or not policy.can_fetch(str(asset_url), USER_AGENT):
            continue
        if attempts >= 8:
            break
        attempts += 1
        try:
            body = await document(client, asset_url, address, asset=kind)
        except HTTPException as exc:
            if exc.status_code != 422:
                raise
            continue
        assets[str(asset_url)] = {
            "body": body,
            "content_type": "text/css" if kind == "style" else "text/javascript",
        }
    transport = httpx.AsyncHTTPTransport(uds=str(socket_path))
    async with httpx.AsyncClient(transport=transport, timeout=11) as renderer:
        result = await renderer.post(
            "http://renderer/render", json={"url": str(url), "html": html, "assets": assets}
        )
        result.raise_for_status()
        return Rendered.model_validate(result.json())


def check_challenge(title: str, content: str) -> None:
    if any(
        marker in (title + " " + content[:500]).lower()
        for marker in ("verify you are human", "just a moment...", "complete the captcha")
    ):
        raise HTTPException(403, "The website requested human verification.")


async def scrape_page(
    client: httpx.AsyncClient, value: str, *, ipv4_only: bool = False
) -> ExtractedPage:
    url = public_url(value)
    address = await pinned_address(url.raw_host.decode("ascii"))
    if ipv4_only and ipaddress.ip_address(address).version != 4:
        raise HTTPException(422, "This page has no IPv4 destination for the verified route.")
    rules = await document(client, url.copy_with(raw_path=b"/robots.txt"), address, robots=True)
    policy = Protego.parse(rules)
    if not policy.can_fetch(str(url), USER_AGENT):
        raise HTTPException(403, "This site's robots.txt disallows scraping this page.")
    html = await document(client, url, address, robots=False)
    parser = PageText()
    parser.feed(html)
    parser.close()
    title = " ".join(" ".join(parser.title).split())
    content = " ".join(" ".join(parser.words).split())
    check_challenge(title, content)
    if len(content) < 300 and parser.has_scripts:
        try:
            async with asyncio.timeout(13):
                rendered = await render_thin_page(client, url, address, policy, parser, html)
        except (TimeoutError, httpx.HTTPError, HTTPException, ValueError):
            rendered = None
        if rendered and rendered.length > len(content):
            check_challenge(title, rendered.text)
            return {
                "url": str(url),
                "title": title[:300],
                "text": rendered.text,
                "total_characters": rendered.length,
                "text_source": "rendered",
            }
    if content:
        return {
            "url": str(url),
            "title": title[:300],
            "text": content[:TEXT_LIMIT],
            "total_characters": len(content),
            "text_source": "body",
        }
    description = parser.descriptions.get("description") or parser.descriptions.get(
        "og:description"
    )
    if description:
        return {
            "url": str(url),
            "title": title[:300],
            "text": description[:TEXT_LIMIT],
            "total_characters": len(description),
            "text_source": "description",
        }
    raise HTTPException(422, "This page returned no readable text or page description.")
