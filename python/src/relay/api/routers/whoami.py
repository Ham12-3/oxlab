"""API-key-authenticated identity check. The scrape endpoints use the same dependency."""

from fastapi import APIRouter

from relay.api.deps import ApiKeyDep
from relay.api.schemas import WhoAmIOut

router = APIRouter(prefix="/v1", tags=["api"])


@router.get("/whoami", response_model=WhoAmIOut)
async def whoami(key: ApiKeyDep) -> WhoAmIOut:
    return WhoAmIOut(
        account_id=key.account_id,
        key_id=key.id,
        key_prefix=key.prefix,
        rate_limit_per_minute=key.rate_limit_per_minute,
    )
