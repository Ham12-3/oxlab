"""Persist scrape scheduling and outcomes from background workers.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("scrape_jobs", sa.Column("available_at", sa.DateTime(timezone=True)))
    op.add_column(
        "scrape_jobs", sa.Column("attempts", sa.Integer(), server_default="0", nullable=False)
    )
    op.drop_constraint(op.f("ck_scrape_jobs_terminal_result"), "scrape_jobs", type_="check")
    op.create_check_constraint(
        op.f("ck_scrape_jobs_state_result"),
        "scrape_jobs",
        "(status = 'queued' AND available_at IS NOT NULL AND books IS NULL AND error IS NULL) OR "
        "(status = 'succeeded' AND available_at IS NULL AND books IS NOT NULL "
        "AND error IS NULL) OR "
        "(status IN ('failed', 'blocked') AND available_at IS NULL AND books IS NULL "
        "AND error IS NOT NULL)",
    )
    op.create_index(
        "ix_scrape_jobs_queue",
        "scrape_jobs",
        ["available_at", "created_at"],
        postgresql_where=sa.text("status = 'queued'"),
    )


def downgrade() -> None:
    op.drop_index("ix_scrape_jobs_queue", table_name="scrape_jobs")
    op.drop_constraint(op.f("ck_scrape_jobs_state_result"), "scrape_jobs", type_="check")
    op.execute(
        "UPDATE scrape_jobs SET status = 'failed', error = 'worker_removed' WHERE status = 'queued'"
    )
    op.execute("UPDATE scrape_jobs SET status = 'failed' WHERE status = 'blocked'")
    op.create_check_constraint(
        op.f("ck_scrape_jobs_terminal_result"),
        "scrape_jobs",
        "(status = 'succeeded' AND books IS NOT NULL AND error IS NULL) OR "
        "(status = 'failed' AND books IS NULL AND error IS NOT NULL)",
    )
    op.drop_column("scrape_jobs", "attempts")
    op.drop_column("scrape_jobs", "available_at")
