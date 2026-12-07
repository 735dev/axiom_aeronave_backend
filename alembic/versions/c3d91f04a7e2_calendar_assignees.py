"""people assigned to a calendar event

Revision ID: c3d91f04a7e2
Revises: e6b21c90a4d8
Create Date: 2026-12-04 14:10:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3d91f04a7e2"
down_revision: str | None = "e6b21c90a4d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "calendar_event_assignee",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["calendar_event.id"],
            name="fk_calendar_event_assignee_event_id_calendar_event",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["app_user.id"],
            name="fk_calendar_event_assignee_user_id_app_user",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("event_id", "user_id", name="pk_calendar_event_assignee"),
    )
    op.create_index("ix_calendar_event_assignee_user_id", "calendar_event_assignee", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_calendar_event_assignee_user_id", table_name="calendar_event_assignee")
    op.drop_table("calendar_event_assignee")
