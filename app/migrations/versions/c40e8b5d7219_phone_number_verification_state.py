"""Track whether a stored phone number has been confirmed

Revision ID: c40e8b5d7219
Revises: a2d907f14c6b
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from alembic import op

revision = "c40e8b5d7219"
down_revision = "a2d907f14c6b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing numbers were asserted by the subject, never confirmed, so they
    # start out unverified rather than being grandfathered in.
    op.add_column(
        "users",
        sa.Column(
            "phone_number_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "phone_number_verified")
