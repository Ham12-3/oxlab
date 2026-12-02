"""Queue account-owned scrapes and reserve a credit for each pending job."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from relay.models import Account, ScrapeJob
from relay.models.base import utcnow
from relay.scraper.fetch import BOOKS_URL
from relay.services.credits import SCRAPE_COST, credit_balances


class InsufficientCreditsError(Exception):
    pass


class JobOptionsConflict(Exception):
    pass


class InactiveAccountError(Exception):
    pass


async def submit_job(
    session: AsyncSession,
    account_id: uuid.UUID,
    idempotency_key: str | None,
    render: bool = False,
    parser: str = "catalog",
) -> tuple[ScrapeJob, bool]:
    """Return the job and whether this call created it."""
    # The account lock serializes reservations and idempotency checks for its callers.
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
            if existing.render != render or existing.parser != parser:
                raise JobOptionsConflict
            await session.commit()
            return existing, False

    _, available = await credit_balances(session, account_id)
    if available < SCRAPE_COST:
        raise InsufficientCreditsError

    job = ScrapeJob(
        account_id=account_id,
        url=BOOKS_URL,
        idempotency_key=idempotency_key,
        status="queued",
        render=render,
        parser=parser,
        available_at=utcnow(),
    )
    session.add(job)
    await session.commit()
    return job, True
