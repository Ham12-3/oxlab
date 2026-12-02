"""Persist the parser option."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "scrape_jobs", sa.Column("parser", sa.String(16), nullable=False, server_default="catalog")
    )


def downgrade() -> None:
    op.drop_column("scrape_jobs", "parser")
