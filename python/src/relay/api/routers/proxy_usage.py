"""Allow callers to read only the usage of the authenticated API key."""

from fastapi import APIRouter
from pydantic import BaseModel

from relay.api.deps import ApiKeyDep, SessionDep
from relay.models import ProxyUsage

router = APIRouter(prefix="/v1/proxy", tags=["api"])


class UsageResponse(BaseModel):
    request_count: int = 0
    response_bytes: int = 0


@router.get("/usage")
async def get_usage(key: ApiKeyDep, session: SessionDep) -> UsageResponse:
    usage = await session.get(ProxyUsage, key.id)
    if usage is None:
        return UsageResponse()
    return UsageResponse(request_count=usage.request_count, response_bytes=usage.response_bytes)
