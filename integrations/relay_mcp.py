"""Local stdio MCP server. Each operation uses the caller's Relay API key."""

import os
from uuid import UUID, uuid4

import httpx
from mcp.server.fastmcp import FastMCP

server = FastMCP("Relay bookstore")


async def api(
    method: str, path: str, *, body: dict[str, object] | None = None, request_id: str | None = None
) -> object:
    key = os.environ.get("RELAY_API_KEY")
    if not key:
        raise ValueError("Set RELAY_API_KEY to a Relay API key")
    headers = {"X-API-Key": key}
    if request_id:
        headers["Idempotency-Key"] = request_id
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:8000", trust_env=False, timeout=10, headers=headers
    ) as client:
        response = await client.request(method, path, json=body)
    if not response.is_success:
        raise ValueError(f"Relay returned HTTP {response.status_code}")
    return response.json()


@server.tool()
async def scrape_books(render: bool = False, request_id: str | None = None) -> object:
    """Queue a bookstore scrape for one credit on success. Reuse the request ID for retries."""
    return await api(
        "POST",
        "/v1/scrape",
        body={"url": "http://target-sim:8080/books", "render": render},
        request_id=request_id or str(uuid4()),
    )


@server.tool()
async def get_job(job_id: UUID) -> object:
    """Read a job's status and extracted book listings."""
    return await api("GET", f"/v1/jobs/{job_id}")


@server.tool()
async def list_jobs() -> object:
    """Read recent jobs belonging to the authenticated account."""
    return await api("GET", "/v1/jobs")


@server.tool()
async def get_credits() -> object:
    """Read the current balance and available scrape credits."""
    return await api("GET", "/v1/credits")


if __name__ == "__main__":
    server.run(transport="stdio")
