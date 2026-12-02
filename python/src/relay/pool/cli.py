"""Operator commands for the local proxy pool."""

import asyncio
from datetime import timedelta

import typer

from relay.config import get_settings
from relay.db import get_engine, get_sessionmaker
from relay.models.base import utcnow
from relay.pool.endpoints import health_status, list_endpoints, seed_fixtures, select_endpoint
from relay.pool.health import check_pool

app = typer.Typer(help="Manage the local proxy pool.", no_args_is_help=True)


def _max_health_age() -> timedelta:
    settings = get_settings()
    return timedelta(seconds=3 * (settings.proxy_check_interval_s + settings.proxy_check_timeout_s))


async def _seed() -> None:
    async with get_sessionmaker().begin() as session:
        await seed_fixtures(session)


@app.command()
def seed() -> None:
    """Ensure the local proxy fixtures are registered."""
    asyncio.run(_seed())
    typer.echo("Local proxy fixtures registered.")


async def _check(watch: bool) -> None:
    settings = get_settings()
    sessions = get_sessionmaker()
    previous = None
    try:
        while True:
            result = await check_pool(sessions, settings.proxy_check_timeout_s)
            if result != previous:
                healthy, total = result
                typer.echo(f"{healthy}/{total} proxies healthy.")
                previous = result
            if not watch:
                return
            await asyncio.sleep(settings.proxy_check_interval_s)
    finally:
        await get_engine().dispose()


@app.command()
def check(watch: bool = typer.Option(False, "--watch")) -> None:
    """Check every proxy once, or keep checking with --watch."""
    asyncio.run(_check(watch))


async def _show() -> None:
    cutoff = utcnow() - _max_health_age()
    async with get_sessionmaker()() as session:
        endpoints = await list_endpoints(session)
    if not endpoints:
        typer.echo("No proxies registered.")
    for endpoint in endpoints:
        typer.echo(f"{endpoint.name}\t{health_status(endpoint, cutoff)}\t{endpoint.url}")


@app.command("list")
def show() -> None:
    """List registered proxies and their health."""
    asyncio.run(_show())


async def _next() -> str | None:
    async with get_sessionmaker().begin() as session:
        endpoint = await select_endpoint(session, _max_health_age())
        return endpoint.name if endpoint is not None else None


@app.command("next")
def next_proxy() -> None:
    """Select the least recently used healthy proxy and print its name."""
    name = asyncio.run(_next())
    if name is None:
        typer.echo("No healthy proxy available.", err=True)
        raise typer.Exit(1)
    typer.echo(name)
