"""add email verification to users

Revision ID: 8b658ade613d
Revises: 58a09f8ce81c
Create Date: 2026-11-26 18:46:52.256483

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8b658ade613d"
down_revision: str | Sequence[str] | None = "58a09f8ce81c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "is_email_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "is_email_verified")
