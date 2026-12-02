"""Application settings, read from environment variables prefixed with RELAY_."""

from datetime import timedelta
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RELAY_", env_file=("../.env", ".env"), extra="ignore"
    )

    database_url: str = "postgresql+asyncpg://relay:relay@localhost:5433/relay"
    redis_url: str = "redis://localhost:6380/0"

    secret_key: SecretStr = Field(min_length=16)
    session_cookie_name: str = "relay_session"
    session_cookie_secure: bool = False
    session_max_age_s: int = 60 * 60 * 24 * 7

    default_rate_limit_per_minute: int = Field(default=60, ge=1)

    admin_email: str | None = None
    admin_password: SecretStr | None = None
    proxy_check_interval_s: float = Field(default=10, gt=0)
    proxy_check_timeout_s: float = Field(default=3, gt=0)
    gateway_token: SecretStr | None = None
    web_token: SecretStr | None = None
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    copilot_model: str = "claude-sonnet-5-5"

    @property
    def proxy_health_max_age(self) -> timedelta:
        return timedelta(seconds=3 * (self.proxy_check_interval_s + self.proxy_check_timeout_s))


class WebRouteSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RELAY_", extra="ignore")
    web_route: Literal["a", "b"]
    web_token: SecretStr = Field(min_length=16)
    brave_search_api_key: SecretStr | None = None
    web_proxy: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
