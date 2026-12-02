"""Entries for the per-account scrape credit ledger."""

import uuid

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from relay.models.base import Base, CreatedAt


class CreditEntry(CreatedAt, Base):
    __tablename__ = "credit_entries"
    __table_args__ = (CheckConstraint("amount <> 0", name="nonzero_amount"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("scrape_jobs.id", ondelete="SET NULL"), unique=True
    )
    amount: Mapped[int]
