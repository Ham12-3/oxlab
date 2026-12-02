"""All ORM models. Import from here so Alembic sees every table."""

from relay.models.account import Account
from relay.models.api_key import ApiKey
from relay.models.base import Base

__all__ = ["Account", "ApiKey", "Base"]
