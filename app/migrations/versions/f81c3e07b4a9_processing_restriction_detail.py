"""Add processing restriction timestamp, reason and index

Revision ID: f81c3e07b4a9
Revises: e5a41b9c7d30
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from alembic import op

revision = "f81c3e07b4a9"
down_revision = "e5a41b9c7d30"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("processing_restricted_at", sa.DateTime(), nullable=True)
    )
    op.add_column(
        "users",
        sa.Column("processing_restriction_reason", sa.String(), nullable=True),
    )
    # Secondary-purpose queries filter on this column on every call.
    op.create_index(
        op.f("ix_users_processing_restricted"),
        "users",
        ["processing_restricted"],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_users_processing_restricted"), table_name="users")
    op.drop_column("users", "processing_restriction_reason")
    op.drop_column("users", "processing_restricted_at")
