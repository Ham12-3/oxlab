"""Private control API used by the Go gateway over Docker networking."""

import uuid
from hmac import compare_digest
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field

from relay.api.deps import ApiKeyDep, RedisDep, SessionDep, SettingsDep
from relay.pool.endpoints import select_endpoint
from relay.pool.sessions import select_for_session
from relay.services.proxy_usage import record_transfer


async def require_gateway_token(
    settings: SettingsDep, x_relay_gateway_token: Annotated[str, Header()] = ""
) -> None:
    expected = settings.gateway_token.get_secret_value() if settings.gateway_token else ""
    if not expected or not compare_digest(expected.encode(), x_relay_gateway_token.encode()):
        raise HTTPException(403, "Gateway authentication required")


app = FastAPI(
    title="Relay Gateway Control",
    dependencies=[Depends(require_gateway_token)],
    openapi_url=None,
)


class RouteRequest(BaseModel):
    session_label: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,32}$")


class RouteResponse(BaseModel):
    key_id: uuid.UUID
    proxy_name: str


class TransferRequest(BaseModel):
    key_id: uuid.UUID
    response_bytes: int = Field(ge=0, le=64 * 1024)


@app.post("/allocate")
async def allocate_proxy(
    body: RouteRequest, key: ApiKeyDep, db: SessionDep, redis: RedisDep, settings: SettingsDep
) -> RouteResponse:
    max_age = settings.proxy_health_max_age
    if body.session_label is None:
        endpoint = await select_endpoint(db, max_age)
    else:
        endpoint = await select_for_session(db, redis, key.id, body.session_label, max_age)
    if endpoint is None:
        raise HTTPException(503, "No healthy proxy available")
    result = RouteResponse(key_id=key.id, proxy_name=endpoint.name)
    await db.commit()
    return result


@app.post("/transfers", status_code=204)
async def add_transfer(body: TransferRequest, db: SessionDep) -> Response:
    await record_transfer(db, body.key_id, body.response_bytes)
    await db.commit()
    return Response(status_code=204)
