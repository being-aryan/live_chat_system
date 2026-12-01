"""harden device tokens for FCM

Revision ID: a4c9e21b7d10
Revises: 9f2d7a6c1b40
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a4c9e21b7d10"
down_revision: str | Sequence[str] | None = "9f2d7a6c1b40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("ix_device_tokens_fcm_token", table_name="device_tokens")
    op.add_column(
        "device_tokens",
        sa.Column("session_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "device_tokens",
        sa.Column("token_hash", sa.String(length=64), nullable=True),
    )
    op.execute(
        "UPDATE device_tokens "
        "SET token_hash = encode(sha256(convert_to(fcm_token, 'UTF8')), 'hex')"
    )
    op.alter_column("device_tokens", "token_hash", nullable=False)
    op.create_foreign_key(
        "fk_device_tokens_session_id",
        "device_tokens",
        "user_sessions",
        ["session_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_device_tokens_session_id",
        "device_tokens",
        ["session_id"],
        unique=False,
    )
    op.create_index(
        "ix_device_tokens_token_hash",
        "device_tokens",
        ["token_hash"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_device_tokens_token_hash", table_name="device_tokens")
    op.drop_index("ix_device_tokens_session_id", table_name="device_tokens")
    op.drop_constraint(
        "fk_device_tokens_session_id",
        "device_tokens",
        type_="foreignkey",
    )
    op.drop_column("device_tokens", "token_hash")
    op.drop_column("device_tokens", "session_id")
    op.create_index(
        "ix_device_tokens_fcm_token",
        "device_tokens",
        ["fcm_token"],
        unique=True,
    )
