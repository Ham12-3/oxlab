"""Credit amounts and account balance queries."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from relay.models import CreditEntry

STARTING_CREDITS = 10
SCRAPE_COST = 1


async def credit_balance(session: AsyncSession, account_id: uuid.UUID) -> int:
    stmt = select(func.sum(CreditEntry.amount)).where(CreditEntry.account_id == account_id)
    return int((await session.scalar(stmt)) or 0)
