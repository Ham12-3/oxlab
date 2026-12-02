"""Dashboard login, logout and current-user endpoints (cookie sessions)."""

from fastapi import APIRouter, HTTPException, Request, Response, status

from relay.api.deps import CodecDep, CurrentAccount, RedisDep, SessionDep, SettingsDep
from relay.api.schemas import AccountOut, LoginIn
from relay.ratelimit.token_bucket import TokenBucket
from relay.services.accounts import authenticate, normalize_email

router = APIRouter(prefix="/v1/auth", tags=["auth"])

LOGIN_ATTEMPTS_PER_MINUTE = 10


@router.post("/login", response_model=AccountOut)
async def login(
    body: LoginIn,
    request: Request,
    response: Response,
    session: SessionDep,
    redis: RedisDep,
    settings: SettingsDep,
    codec: CodecDep,
) -> AccountOut:
    client_ip = request.client.host if request.client else "unknown"
    bucket_key = f"login:{client_ip}:{normalize_email(body.email)}"
    attempt = await TokenBucket(redis).take(bucket_key, LOGIN_ATTEMPTS_PER_MINUTE)
    if not attempt.allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many login attempts",
            headers={"Retry-After": str(attempt.retry_after_s)},
        )

    account = await authenticate(session, email=body.email, password=body.password)
    if account is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")

    response.set_cookie(
        settings.session_cookie_name,
        codec.encode(account.id),
        max_age=settings.session_max_age_s,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
    )
    return AccountOut.model_validate(account)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(response: Response, settings: SettingsDep) -> None:
    response.delete_cookie(settings.session_cookie_name)


@router.get("/me", response_model=AccountOut)
async def me(account: CurrentAccount) -> AccountOut:
    return AccountOut.model_validate(account)
