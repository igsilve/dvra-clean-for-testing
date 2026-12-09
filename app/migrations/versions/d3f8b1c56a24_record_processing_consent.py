"""Record processing consent alongside the user

Revision ID: d3f8b1c56a24
Revises: c7e2a9418d55
Create Date: 2026-12-08

Existing rows default to not having consented. That is deliberate: consent
must never be inferred for accounts created before it was captured, so those
users are treated as needing to consent rather than being backfilled as
having done so.
"""

import sqlalchemy as sa
from alembic import op

revision = "d3f8b1c56a24"
down_revision = "c7e2a9418d55"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
        "users", sa.Column("privacy_notice_version", sa.String(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("users", "privacy_notice_version")
    op.drop_column("users", "consent_granted_at")
    op.drop_column("users", "consent_to_processing")
