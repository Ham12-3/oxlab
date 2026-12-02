"""Customer accounts. They log in to the dashboard and own API keys and proxy users."""

from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from relay.models.base import Base, CreatedAt, UUIDPk

if TYPE_CHECKING:
    from relay.models.api_key import ApiKey


class Account(UUIDPk, CreatedAt, Base):
    __tablename__ = "accounts"

    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(default=False)
    is_active: Mapped[bool] = mapped_column(default=True)

    api_keys: Mapped[list["ApiKey"]] = relationship(back_populates="account")
