"""Record consent withdrawal and processing restriction

Revision ID: e5a41b9c7d30
Revises: d3f8b1c56a24
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from alembic import op

revision = "e5a41b9c7d30"
down_revision = "d3f8b1c56a24"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("consent_withdrawn_at", sa.DateTime(), nullable=True)
    )
    op.add_column(
        "users",
        sa.Column(
            "processing_restricted",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "processing_restricted")
    op.drop_column("users", "consent_withdrawn_at")
