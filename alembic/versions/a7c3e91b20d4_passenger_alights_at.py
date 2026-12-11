"""passenger alights at

Revision ID: a7c3e91b20d4
Revises: c3d91f04a7e2
Create Date: 2026-12-11 18:40:00.000000
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e91b20d4"
down_revision: str | None = "c3d91f04a7e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ticket_passenger", sa.Column("alights_at", sa.String(length=10), nullable=True))


def downgrade() -> None:
    op.drop_column("ticket_passenger", "alights_at")
