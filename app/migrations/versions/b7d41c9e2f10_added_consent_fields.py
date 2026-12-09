"""added consent fields

Revision ID: b7d41c9e2f10
Revises: f23331e973f8
Create Date: 2026-12-08 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d41c9e2f10"
down_revision: Union[str, None] = "f23331e973f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Existing rows have no recorded consent, so they are backfilled as false
    # rather than assumed to have agreed.
    op.add_column(
        "users",
        sa.Column(
            "consent_to_processing",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column("users", sa.Column("consent_granted_at", sa.DateTime(), nullable=True))
    op.add_column(
        "users", sa.Column("consent_withdrawn_at", sa.DateTime(), nullable=True)
    )
    op.add_column(
        "users", sa.Column("privacy_notice_version", sa.String(), nullable=True)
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
    op.drop_column("users", "privacy_notice_version")
    op.drop_column("users", "consent_withdrawn_at")
    op.drop_column("users", "consent_granted_at")
    op.drop_column("users", "consent_to_processing")
