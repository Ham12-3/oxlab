"""Credit amounts and account balance queries."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from relay.models import CreditEntry, ScrapeJob

STARTING_CREDITS = 10
SCRAPE_COST = 1


async def credit_balances(session: AsyncSession, account_id: uuid.UUID) -> tuple[int, int]:
    ledger = select(func.sum(CreditEntry.amount)).where(CreditEntry.account_id == account_id)
    pending = select(func.count()).where(
        ScrapeJob.account_id == account_id, ScrapeJob.status == "queued"
    )
    # A single snapshot sees the debit and the removal of its reservation together.
    total, queued = (
        await session.execute(select(ledger.scalar_subquery(), pending.scalar_subquery()))
    ).one()
    balance = int(total or 0)
    return balance, balance - queued * SCRAPE_COST
