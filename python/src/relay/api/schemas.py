"""Request and response models for the public API."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class LoginIn(BaseModel):
    # Not EmailStr: login must work for any stored email, including ones created by the CLI.
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    is_admin: bool
    is_active: bool
    created_at: datetime


class AccountCreateIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=1024)
    is_admin: bool = False


class ApiKeyCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    rate_limit_per_minute: int | None = Field(default=None, ge=1, le=100_000)
    respect_robots_txt: bool = True


class ApiKeyUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    rate_limit_per_minute: int | None = Field(default=None, ge=1, le=100_000)
    respect_robots_txt: bool | None = None


class ApiKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    prefix: str
    rate_limit_per_minute: int
    respect_robots_txt: bool
    is_active: bool
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiKeyCreatedOut(ApiKeyOut):
    key: str = Field(description="The full key. Shown once; store it now.")


class WhoAmIOut(BaseModel):
    account_id: uuid.UUID
    key_id: uuid.UUID
    key_prefix: str
    rate_limit_per_minute: int
