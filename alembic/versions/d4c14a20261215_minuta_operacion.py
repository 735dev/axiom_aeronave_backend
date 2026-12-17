"""Client origin, minor birth record, and a calendar block on a tail.

Revision ID: d4c14a20261215
Revises: a7c3e91b20d4
Create Date: 2026-12-15 09:00:00.000000
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4c14a20261215"
down_revision: str | None = "a7c3e91b20d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "client",
        sa.Column("is_foreign", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("ticket_passenger", sa.Column("birth_record", sa.String(length=80), nullable=True))
    op.add_column(
        "calendar_event",
        sa.Column("aircraft_code", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "calendar_event",
        sa.Column("blocks_aircraft", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("calendar_event", "blocks_aircraft")
    op.drop_column("calendar_event", "aircraft_code")
    op.drop_column("ticket_passenger", "birth_record")
    op.drop_column("client", "is_foreign")
