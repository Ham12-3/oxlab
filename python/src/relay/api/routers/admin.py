"""Admin-only account management."""

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from relay.api.deps import AdminAccount, SessionDep
from relay.api.schemas import AccountCreateIn, AccountOut
from relay.models import Account
from relay.services.accounts import EmailTakenError, create_account

router = APIRouter(prefix="/v1/admin", tags=["admin"])


@router.get("/accounts", response_model=list[AccountOut])
async def list_accounts(_: AdminAccount, session: SessionDep) -> list[AccountOut]:
    accounts = await session.scalars(select(Account).order_by(Account.created_at))
    return [AccountOut.model_validate(a) for a in accounts]


@router.post("/accounts", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
async def create(body: AccountCreateIn, _: AdminAccount, session: SessionDep) -> AccountOut:
    try:
        account = await create_account(
            session, email=body.email, password=body.password, is_admin=body.is_admin
        )
    except EmailTakenError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered") from None
    await session.commit()
    return AccountOut.model_validate(account)
