"""Account creation and password login."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from relay.models import Account, CreditEntry
from relay.security.passwords import hash_password, verify_password
from relay.services.credits import STARTING_CREDITS

# Verified against when the email is unknown, so a miss takes as long as a wrong password.
_DUMMY_HASH = hash_password("relay-dummy-password")


class EmailTakenError(Exception):
    pass


def normalize_email(email: str) -> str:
    return email.strip().lower()


async def get_by_email(session: AsyncSession, email: str) -> Account | None:
    stmt = select(Account).where(func.lower(Account.email) == normalize_email(email))
    return await session.scalar(stmt)


async def create_account(
    session: AsyncSession, *, email: str, password: str, is_admin: bool = False
) -> Account:
    if await get_by_email(session, email) is not None:
        raise EmailTakenError(email)
    account = Account(
        email=normalize_email(email),
        password_hash=hash_password(password),
        is_admin=is_admin,
        is_active=True,
    )
    session.add(account)
    await session.flush()
    session.add(CreditEntry(account_id=account.id, amount=STARTING_CREDITS))
    return account


async def authenticate(session: AsyncSession, *, email: str, password: str) -> Account | None:
    account = await get_by_email(session, email)
    if account is None:
        verify_password(_DUMMY_HASH, password)
        return None
    if not verify_password(account.password_hash, password) or not account.is_active:
        return None
    return account
