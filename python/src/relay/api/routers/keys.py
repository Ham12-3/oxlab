"""Manage the logged-in account's API keys."""

import uuid

from fastapi import APIRouter, HTTPException, status

from relay.api.deps import CurrentAccount, SessionDep, SettingsDep
from relay.api.schemas import ApiKeyCreatedOut, ApiKeyCreateIn, ApiKeyOut, ApiKeyUpdateIn
from relay.models import ApiKey
from relay.services import api_keys

router = APIRouter(prefix="/v1/keys", tags=["api keys"])


@router.get("", response_model=list[ApiKeyOut])
async def list_keys(account: CurrentAccount, session: SessionDep) -> list[ApiKeyOut]:
    keys = await api_keys.list_keys(session, account.id)
    return [ApiKeyOut.model_validate(k) for k in keys]


@router.post("", response_model=ApiKeyCreatedOut, status_code=status.HTTP_201_CREATED)
async def create_key(
    body: ApiKeyCreateIn, account: CurrentAccount, session: SessionDep, settings: SettingsDep
) -> ApiKeyCreatedOut:
    created = await api_keys.create_key(
        session,
        account_id=account.id,
        name=body.name,
        rate_limit_per_minute=body.rate_limit_per_minute or settings.default_rate_limit_per_minute,
        respect_robots_txt=body.respect_robots_txt,
    )
    await session.commit()
    out = ApiKeyOut.model_validate(created.key)
    return ApiKeyCreatedOut(**out.model_dump(), key=created.plaintext)


async def _owned_key(session: SessionDep, account: CurrentAccount, key_id: uuid.UUID) -> ApiKey:
    key = await api_keys.get_owned_key(session, account.id, key_id)
    if key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "API key not found")
    return key


@router.patch("/{key_id}", response_model=ApiKeyOut)
async def update_key(
    key_id: uuid.UUID, body: ApiKeyUpdateIn, account: CurrentAccount, session: SessionDep
) -> ApiKeyOut:
    key = await _owned_key(session, account, key_id)
    if not key.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "API key is revoked")
    for field, value in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(key, field, value)
    await session.commit()
    return ApiKeyOut.model_validate(key)


@router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_key(key_id: uuid.UUID, account: CurrentAccount, session: SessionDep) -> None:
    key = await _owned_key(session, account, key_id)
    api_keys.revoke(key)
    await session.commit()
