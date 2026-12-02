"""Add the proxy pool.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "proxy_endpoints",
        sa.Column("name", sa.String(63), nullable=False),
        sa.Column("url", sa.String(255), nullable=False),
        sa.Column("is_healthy", sa.Boolean()),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        sa.Column("selected_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_proxy_endpoints")),
        sa.UniqueConstraint("url", name=op.f("uq_proxy_endpoints_url")),
    )


def downgrade() -> None:
    op.drop_table("proxy_endpoints")
