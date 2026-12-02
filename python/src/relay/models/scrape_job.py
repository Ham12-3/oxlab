"""Stored results and failures for account-owned scrape jobs."""

import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from relay.models.base import Base, CreatedAt, UUIDPk
from relay.scraper.catalog import Book

JobStatus = Literal["queued", "succeeded", "failed", "blocked"]

JOB_RESULT_CONSTRAINT = (
    "(status = 'queued' AND available_at IS NOT NULL AND books IS NULL AND error IS NULL) OR "
    "(status = 'succeeded' AND available_at IS NULL AND books IS NOT NULL AND error IS NULL) OR "
    "(status IN ('failed', 'blocked') AND available_at IS NULL AND books IS NULL "
    "AND error IS NOT NULL)"
)


class ScrapeJob(UUIDPk, CreatedAt, Base):
    __tablename__ = "scrape_jobs"
    __table_args__ = (
        UniqueConstraint("account_id", "idempotency_key"),
        CheckConstraint(JOB_RESULT_CONSTRAINT, name="state_result"),
        Index(
            "ix_scrape_jobs_queue",
            "available_at",
            "created_at",
            postgresql_where=text("status = 'queued'"),
        ),
    )

    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    url: Mapped[str] = mapped_column(String(255))
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[JobStatus] = mapped_column(String(16))
    render: Mapped[bool] = mapped_column(server_default=text("false"))
    parser: Mapped[str] = mapped_column(String(16), server_default="catalog")
    attempts: Mapped[int] = mapped_column(server_default="0")
    available_at: Mapped[datetime | None]
    books: Mapped[list[Book] | None] = mapped_column(JSONB(none_as_null=True))
    error: Mapped[str | None] = mapped_column(String(40))
