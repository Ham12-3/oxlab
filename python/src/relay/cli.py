"""Command line tools for account setup and the proxy pool."""

import asyncio

import typer

from relay.config import get_settings
from relay.db import get_engine, get_sessionmaker
from relay.pool.cli import app as proxies_app
from relay.services.accounts import create_account, get_by_email

app = typer.Typer(no_args_is_help=True)
app.add_typer(proxies_app, name="proxies")


async def _ensure_admin(email: str, password: str) -> bool:
    """Create an admin account unless the email exists. Returns True if created."""
    async with get_sessionmaker()() as session:
        if await get_by_email(session, email) is not None:
            return False
        await create_account(session, email=email, password=password, is_admin=True)
        await session.commit()
    await get_engine().dispose()
    return True


@app.command("create-admin")
def create_admin(
    email: str = typer.Option(..., prompt=True),
    password: str = typer.Option(..., prompt=True, hide_input=True, confirmation_prompt=True),
) -> None:
    """Create an admin account."""
    created = asyncio.run(_ensure_admin(email, password))
    typer.echo("Admin created." if created else "That email already exists.")


@app.command()
def bootstrap() -> None:
    """Create the admin from RELAY_ADMIN_EMAIL / RELAY_ADMIN_PASSWORD if it is missing."""
    settings = get_settings()
    if not settings.admin_email or settings.admin_password is None:
        typer.echo("RELAY_ADMIN_EMAIL/RELAY_ADMIN_PASSWORD not set; skipping admin bootstrap.")
        return
    created = asyncio.run(
        _ensure_admin(settings.admin_email, settings.admin_password.get_secret_value())
    )
    typer.echo("Admin created." if created else "Admin already exists.")
