"""harden password reset

Adds the server-side attempt counter and the credential generation counter
used to strand access tokens issued before a password change.

Revision ID: c3e85a7b1d24
Revises: b7d41c9e2f10
Create Date: 2026-12-08

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3e85a7b1d24"
down_revision: Union[str, None] = "b7d41c9e2f10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "reset_password_attempts",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "token_version",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    # Any code issued before this migration is stored in plaintext and cannot
    # be matched against the new keyed digest, so clear the in-flight ones
    # rather than leave codes that can never succeed.
    op.execute(
        "UPDATE users SET reset_password_code = NULL, "
        "reset_password_code_expiry_date = NULL"
    )


def downgrade() -> None:
    op.drop_column("users", "token_version")
    op.drop_column("users", "reset_password_attempts")
