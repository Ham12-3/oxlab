"""Run scrape jobs and commit completed results and charges together."""

import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from relay.models import Account, CreditEntry, ScrapeJob
from relay.scraper.fetch import BOOKS_URL, ScrapeError, fetch_books
from relay.services.credits import SCRAPE_COST, credit_balance


class InsufficientCreditsError(Exception):
    pass


class InactiveAccountError(Exception):
    pass


async def run_job(
    session: AsyncSession,
    account_id: uuid.UUID,
    client: httpx.AsyncClient,
    idempotency_key: str | None,
) -> tuple[ScrapeJob, bool]:
    """Return the job and whether this call created it."""
    # A bounded fetch runs inside the account lock to prevent double charges or overspending.
    lock = select(Account.id).where(Account.id == account_id, Account.is_active.is_(True))
    if await session.scalar(lock.with_for_update()) is None:
        raise InactiveAccountError

    if idempotency_key is not None:
        existing = await session.scalar(
            select(ScrapeJob).where(
                ScrapeJob.account_id == account_id, ScrapeJob.idempotency_key == idempotency_key
            )
        )
        if existing is not None:
            await session.commit()
            return existing, False

    if await credit_balance(session, account_id) < SCRAPE_COST:
        raise InsufficientCreditsError

    job = ScrapeJob(account_id=account_id, url=BOOKS_URL, idempotency_key=idempotency_key)
    try:
        job.books = await fetch_books(client)
        job.status = "succeeded"
    except ScrapeError as exc:
        job.status = "failed"
        job.error = exc.code

    session.add(job)
    await session.flush()
    if job.status == "succeeded":
        session.add(CreditEntry(account_id=account_id, job_id=job.id, amount=-SCRAPE_COST))
    await session.commit()
    return job, True
