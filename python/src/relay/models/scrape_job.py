"""Stored results and failures for account-owned scrape jobs."""

import uuid
from typing import Literal

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from relay.models.base import Base, CreatedAt, UUIDPk
from relay.scraper.catalog import Book

JobStatus = Literal["succeeded", "failed"]

JOB_RESULT_CONSTRAINT = (
    "(status = 'succeeded' AND books IS NOT NULL AND error IS NULL) OR "
    "(status = 'failed' AND books IS NULL AND error IS NOT NULL)"
)


class ScrapeJob(UUIDPk, CreatedAt, Base):
    __tablename__ = "scrape_jobs"
    __table_args__ = (
        UniqueConstraint("account_id", "idempotency_key"),
        CheckConstraint(JOB_RESULT_CONSTRAINT, name="terminal_result"),
    )

    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    url: Mapped[str] = mapped_column(String(255))
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[JobStatus] = mapped_column(String(16))
    books: Mapped[list[Book] | None] = mapped_column(JSONB(none_as_null=True))
    error: Mapped[str | None] = mapped_column(String(40))
