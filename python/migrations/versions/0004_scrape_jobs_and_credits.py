"""Store scrape jobs and seed a credit ledger for existing accounts.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "scrape_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("url", sa.String(255), nullable=False),
        sa.Column("idempotency_key", sa.String(128)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("books", postgresql.JSONB()),
        sa.Column("error", sa.String(40)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(status = 'succeeded' AND books IS NOT NULL AND error IS NULL) OR "
            "(status = 'failed' AND books IS NULL AND error IS NOT NULL)",
            name=op.f("ck_scrape_jobs_terminal_result"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name=op.f("fk_scrape_jobs_account_id_accounts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scrape_jobs")),
        sa.UniqueConstraint(
            "account_id", "idempotency_key", name=op.f("uq_scrape_jobs_account_id")
        ),
    )
    op.create_index(op.f("ix_scrape_jobs_account_id"), "scrape_jobs", ["account_id"])

    ledger = op.create_table(
        "credit_entries",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid()),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("amount <> 0", name=op.f("ck_credit_entries_nonzero_amount")),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name=op.f("fk_credit_entries_account_id_accounts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["scrape_jobs.id"],
            name=op.f("fk_credit_entries_job_id_scrape_jobs"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_credit_entries")),
        sa.UniqueConstraint("job_id", name=op.f("uq_credit_entries_job_id")),
    )
    op.create_index(op.f("ix_credit_entries_account_id"), "credit_entries", ["account_id"])

    accounts = sa.table("accounts", sa.column("id", sa.Uuid()))
    op.execute(
        ledger.insert().from_select(
            ["account_id", "amount"], sa.select(accounts.c.id, sa.literal(10))
        )
    )


def downgrade() -> None:
    op.drop_table("credit_entries")
    op.drop_table("scrape_jobs")
