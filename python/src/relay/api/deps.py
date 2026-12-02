"""FastAPI dependencies: database, Redis, dashboard sessions and API key auth."""

from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from relay.config import Settings, get_settings
from relay.db import get_session
from relay.models import Account, ApiKey
from relay.ratelimit.token_bucket import TokenBucket
from relay.redis_client import get_redis
from relay.security.sessions import SessionCodec
from relay.services.api_keys import authenticate_key

SessionDep = Annotated[AsyncSession, Depends(get_session)]
RedisDep = Annotated[Redis, Depends(get_redis)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_session_codec(settings: SettingsDep) -> SessionCodec:
    return SessionCodec(settings.secret_key.get_secret_value(), settings.session_max_age_s)


CodecDep = Annotated[SessionCodec, Depends(get_session_codec)]

_UNAUTHENTICATED = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not logged in")


async def current_account(
    request: Request, session: SessionDep, settings: SettingsDep, codec: CodecDep
) -> Account:
    token = request.cookies.get(settings.session_cookie_name)
    account_id = codec.decode(token) if token else None
    if account_id is None:
        raise _UNAUTHENTICATED
    account = await session.get(Account, account_id)
    if account is None or not account.is_active:
        raise _UNAUTHENTICATED
    return account


CurrentAccount = Annotated[Account, Depends(current_account)]


async def require_admin(account: CurrentAccount) -> Account:
    if not account.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin only")
    return account


AdminAccount = Annotated[Account, Depends(require_admin)]


def _extract_key(authorization: str | None, x_api_key: str | None) -> str | None:
    if x_api_key:
        return x_api_key.strip()
    if authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer" and value:
            return value.strip()
    return None


async def api_key_auth(
    response: Response,
    session: SessionDep,
    redis: RedisDep,
    authorization: Annotated[str | None, Header()] = None,
    x_api_key: Annotated[str | None, Header()] = None,
) -> ApiKey:
    """Authenticate an API key and charge one token from its rate-limit bucket."""
    plaintext = _extract_key(authorization, x_api_key)
    key = await authenticate_key(session, plaintext) if plaintext else None
    if key is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Missing or invalid API key",
            headers={"WWW-Authenticate": "Bearer"},
        )
    result = await TokenBucket(redis).take(f"key:{key.id}", key.rate_limit_per_minute)
    limit_headers = {
        "X-RateLimit-Limit": str(key.rate_limit_per_minute),
        "X-RateLimit-Remaining": str(result.remaining),
    }
    if not result.allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Rate limit exceeded",
            headers={**limit_headers, "Retry-After": str(result.retry_after_s)},
        )
    response.headers.update(limit_headers)
    return key


ApiKeyDep = Annotated[ApiKey, Depends(api_key_auth)]
