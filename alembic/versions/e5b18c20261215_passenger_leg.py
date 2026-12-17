"""Where each person boards, and which leg of a round trip they fly.

Revision ID: e5b18c20261215
Revises: d4c14a20261215
Create Date: 2026-12-15 09:40:00.000000
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e5b18c20261215"
down_revision: str | None = "d4c14a20261215"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ticket_passenger", sa.Column("boards_at", sa.String(length=10), nullable=True))
    op.add_column("ticket_passenger", sa.Column("leg", sa.String(length=10), nullable=True))


def downgrade() -> None:
    op.drop_column("ticket_passenger", "leg")
    op.drop_column("ticket_passenger", "boards_at")
