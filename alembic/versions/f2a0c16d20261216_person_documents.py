"""Person documents, fitness and the traveled mark.

Revision ID: f2a0c16d20261216
Revises: f2b81d04c6e3
Create Date: 2026-12-16 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f2a0c16d20261216"
down_revision: str | None = "f2b81d04c6e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("person", sa.Column("birth_record", sa.String(length=80), nullable=True))
    op.add_column(
        "person",
        sa.Column(
            "documents",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column("person", sa.Column("travels_with_parents", sa.Boolean(), nullable=True))
    op.add_column("person", sa.Column("notarized_permit", sa.String(length=80), nullable=True))
    op.add_column(
        "person",
        sa.Column("has_disability", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("person", sa.Column("disability_note", sa.String(length=200), nullable=True))
    op.add_column(
        "person",
        sa.Column("flight_status", sa.String(length=10), nullable=False, server_default="fit"),
    )
    op.alter_column("person", "document_key", type_=sa.String(length=80))
    op.create_check_constraint(
        "ck_person_flight_status", "person", "flight_status IN ('fit', 'unfit')"
    )

    op.add_column(
        "ticket_passenger",
        sa.Column(
            "documents",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "ticket_passenger", sa.Column("travels_with_parents", sa.Boolean(), nullable=True)
    )
    op.add_column(
        "ticket_passenger", sa.Column("notarized_permit", sa.String(length=80), nullable=True)
    )
    op.add_column(
        "ticket_passenger", sa.Column("disability_note", sa.String(length=200), nullable=True)
    )
    op.add_column(
        "ticket_passenger",
        sa.Column("traveled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.alter_column("ticket_passenger", "document_key", type_=sa.String(length=80))


def downgrade() -> None:
    op.alter_column("ticket_passenger", "document_key", type_=sa.String(length=40))
    op.drop_column("ticket_passenger", "traveled")
    op.drop_column("ticket_passenger", "disability_note")
    op.drop_column("ticket_passenger", "notarized_permit")
    op.drop_column("ticket_passenger", "travels_with_parents")
    op.drop_column("ticket_passenger", "documents")

    op.drop_constraint("ck_person_flight_status", "person", type_="check")
    op.alter_column("person", "document_key", type_=sa.String(length=40))
    op.drop_column("person", "flight_status")
    op.drop_column("person", "disability_note")
    op.drop_column("person", "has_disability")
    op.drop_column("person", "notarized_permit")
    op.drop_column("person", "travels_with_parents")
    op.drop_column("person", "documents")
    op.drop_column("person", "birth_record")
