"""Upstream addresses and the pool's most recent health and selection records."""

from datetime import datetime

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from relay.models.base import Base


class ProxyEndpoint(Base):
    __tablename__ = "proxy_endpoints"

    name: Mapped[str] = mapped_column(String(63), primary_key=True)
    url: Mapped[str] = mapped_column(String(255), unique=True)
    is_healthy: Mapped[bool | None]
    checked_at: Mapped[datetime | None]
    selected_at: Mapped[datetime | None]
