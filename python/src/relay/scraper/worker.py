"""Process the durable local scrape queue one attempt at a time."""

import asyncio
import logging
from datetime import timedelta
from math import ceil
from urllib.robotparser import RobotFileParser

import httpx
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from relay.db import get_engine, get_sessionmaker
from relay.models import CreditEntry, ScrapeJob
from relay.models.base import utcnow
from relay.redis_client import get_redis
from relay.scraper.fetch import (
    BOOKS_URL,
    ROBOTS_URL,
    USER_AGENT,
    ScrapeError,
    fetch_books,
    fetch_robots,
    scrape_client,
)
from relay.services.credits import SCRAPE_COST

MAX_ATTEMPTS = 3
MIN_REQUEST_INTERVAL_MS = 1000
POLL_INTERVAL_S = 0.5
PACE_KEY = "relay:scrape:target-sim:next-request"
logger = logging.getLogger(__name__)


async def _start_request(redis: Redis) -> None:
    remaining_ms = await redis.pttl(PACE_KEY)
    if remaining_ms > 0:
        await asyncio.sleep(remaining_ms / 1000)
    await redis.set(PACE_KEY, "wait", px=MIN_REQUEST_INTERVAL_MS)


async def work_once(session: AsyncSession, redis: Redis, client: httpx.AsyncClient) -> bool:
    """Process a due job within the caller's transaction. Return whether it ran."""
    # Keep a single worker active per target, including while checking robots.txt.
    lock = select(func.pg_try_advisory_xact_lock(func.hashtextextended(PACE_KEY, 0)))
    if not await session.scalar(lock) or await redis.pttl(PACE_KEY) > 0:
        return False

    stmt = (
        select(ScrapeJob)
        .where(ScrapeJob.status == "queued", ScrapeJob.available_at <= utcnow())
        .order_by(ScrapeJob.available_at, ScrapeJob.created_at)
        .limit(1)
        .with_for_update()
    )
    job = await session.scalar(stmt)
    if job is None:
        return False

    job.attempts += 1
    try:
        await _start_request(redis)
        policy = RobotFileParser(ROBOTS_URL)
        policy.parse((await fetch_robots(client)).splitlines())
        if not policy.can_fetch(USER_AGENT, BOOKS_URL):
            raise ScrapeError("robots_denied", blocked=True)
        await _start_request(redis)
        job.books = await fetch_books(client, job.render, job.parser)
    except ScrapeError as exc:
        if exc.cooldown_seconds:
            cooldown_ms = max(MIN_REQUEST_INTERVAL_MS, ceil(exc.cooldown_seconds * 1000))
            await redis.set(PACE_KEY, "wait", px=cooldown_ms)
        if exc.retryable and job.attempts < MAX_ATTEMPTS:
            job.available_at = utcnow() + timedelta(seconds=2**job.attempts)
            return True
        job.status = "blocked" if exc.blocked else "failed"
        job.error = exc.code
    else:
        job.status = "succeeded"
        session.add(CreditEntry(account_id=job.account_id, job_id=job.id, amount=-SCRAPE_COST))
    job.available_at = None
    return True


async def run_worker() -> None:
    sessions = get_sessionmaker()
    redis = get_redis()
    try:
        async with scrape_client() as client:
            while True:
                try:
                    async with sessions.begin() as session:
                        worked = await work_once(session, redis, client)
                    if worked:
                        continue
                except (SQLAlchemyError, RedisError) as exc:
                    logger.warning("Scrape queue temporarily unavailable (%s)", type(exc).__name__)
                await asyncio.sleep(POLL_INTERVAL_S)
    finally:
        await redis.aclose()
        await get_engine().dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_worker())
