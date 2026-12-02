"""Shared fixtures.

Database tests run against a real Postgres (the Compose one, on the host port) in a
dedicated ``relay_test`` database. The schema is built with the Alembic migrations, and every
test runs inside a transaction that is rolled back. Redis is faked with fakeredis.
"""

import os
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fakeredis import FakeAsyncRedis
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Connection, make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from relay.api.main import create_app
from relay.config import Settings, get_settings
from relay.db import get_session
from relay.models import Account
from relay.redis_client import get_redis
from relay.services.accounts import create_account

PYTHON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST_PASSWORD = "correct horse battery"


class _TestEnv(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RELAY_", env_file="../.env", extra="ignore")
    test_database_url: str = "postgresql+asyncpg://relay:relay@localhost:5433/relay_test"


TEST_DATABASE_URL = _TestEnv().test_database_url


def _alembic_config(connection: Connection) -> Config:
    cfg = Config(os.path.join(PYTHON_DIR, "alembic.ini"))
    cfg.attributes["connection"] = connection
    return cfg


def _migrate_roundtrip(connection: Connection) -> None:
    cfg = _alembic_config(connection)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


async def _recreate_database(url: str) -> None:
    target = make_url(url)
    admin = create_async_engine(
        target.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    async with admin.connect() as conn:
        await conn.execute(text(f'DROP DATABASE IF EXISTS "{target.database}" WITH (FORCE)'))
        await conn.execute(text(f'CREATE DATABASE "{target.database}"'))
    await admin.dispose()


@pytest.fixture(scope="session")
def test_settings() -> Settings:
    return Settings(
        database_url=TEST_DATABASE_URL,
        secret_key=SecretStr("test-secret-key-0123456789"),
        default_rate_limit_per_minute=60,
    )


@pytest.fixture(scope="session")
async def engine() -> AsyncIterator[AsyncEngine]:
    await _recreate_database(TEST_DATABASE_URL)
    eng = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    async with eng.begin() as conn:
        await conn.run_sync(_migrate_roundtrip)
    yield eng
    await eng.dispose()


@pytest.fixture
async def db_session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A session whose commits become savepoints inside an outer, rolled-back transaction."""
    async with engine.connect() as conn:
        outer = await conn.begin()
        session = AsyncSession(
            bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        try:
            yield session
        finally:
            await session.close()
            await outer.rollback()


@pytest.fixture
def redis() -> FakeAsyncRedis:
    return FakeAsyncRedis(decode_responses=True)


@pytest.fixture
def api_app(db_session: AsyncSession, redis: FakeAsyncRedis, test_settings: Settings) -> FastAPI:
    app = create_app()

    async def _session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_redis] = lambda: redis
    app.dependency_overrides[get_settings] = lambda: test_settings
    return app


@pytest.fixture
async def client(api_app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=api_app), base_url="http://test") as c:
        yield c


AccountFactory = Callable[..., Coroutine[Any, Any, Account]]


@pytest.fixture
def make_account(db_session: AsyncSession) -> AccountFactory:
    counter = 0

    async def _make(
        email: str | None = None, *, is_admin: bool = False, password: str = TEST_PASSWORD
    ) -> Account:
        nonlocal counter
        counter += 1
        account = await create_account(
            db_session,
            email=email or f"user{counter}@example.com",
            password=password,
            is_admin=is_admin,
        )
        await db_session.commit()
        return account

    return _make


async def login(client: AsyncClient, account: Account, password: str = TEST_PASSWORD) -> None:
    resp = await client.post("/v1/auth/login", json={"email": account.email, "password": password})
    assert resp.status_code == 200, resp.text
