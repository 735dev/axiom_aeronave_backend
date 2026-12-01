"""role sees the whole ticket

Revision ID: f1a9c3e70b21
Revises: e8c41b7a2d90
Create Date: 2026-11-30 12:00:00.000000
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "f1a9c3e70b21"
down_revision: str | None = "e8c41b7a2d90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("role")}
    if "sees_full_ticket" in columns:
        return
    op.add_column(
        "role",
        sa.Column(
            "sees_full_ticket",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )


def downgrade() -> None:
    op.drop_column("role", "sees_full_ticket")
