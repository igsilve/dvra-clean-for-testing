"""Encrypt personal data at rest and add the phone number blind index

Revision ID: c7e2a9418d55
Revises: b1d4f7a2c903
Create Date: 2026-12-08

Existing rows hold cleartext. They are not rewritten here because the
migration account has no access to the field-encryption key, and reading the
key into the migration process would widen its exposure. Operators should run
the application's re-encryption routine with the key available after this
migration applies.
"""

import sqlalchemy as sa
from alembic import op

revision = "c7e2a9418d55"
down_revision = "b1d4f7a2c903"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Ciphertext is longer than the value it replaces, so the columns stay
    # unbounded String rather than gaining a length that would truncate it.
    op.add_column(
        "users", sa.Column("phone_number_index", sa.String(), nullable=True)
    )
    op.create_index(
        op.f("ix_users_phone_number_index"),
        "users",
        ["phone_number_index"],
        unique=True,
    )

    # Equality lookups move to the blind index; the encrypted column can no
    # longer be matched directly and so is no longer unique or indexed.
    op.drop_index(op.f("ix_users_phone_number"), table_name="users")


def downgrade() -> None:
    op.create_index(
        op.f("ix_users_phone_number"), "users", ["phone_number"], unique=True
    )
    op.drop_index(op.f("ix_users_phone_number_index"), table_name="users")
    op.drop_column("users", "phone_number_index")
