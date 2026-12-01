"""clients and persons

Revision ID: c4e91a07b6d3
Revises: e8c41b7a2d90
Create Date: 2026-11-30 18:00:00.000000
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "c4e91a07b6d3"
down_revision: str | None = "e8c41b7a2d90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "client",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("full_name", sa.String(length=200), nullable=False),
        sa.Column("document_type", sa.String(length=20), nullable=False),
        sa.Column("document_number", sa.String(length=40), nullable=False),
        sa.Column("passport_number", sa.String(length=40), nullable=True),
        sa.Column("name_key", sa.String(length=200), nullable=False),
        sa.Column("document_key", sa.String(length=60), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_client"),
        sa.UniqueConstraint("document_key", name="uq_client_document_key"),
    )
    op.create_table(
        "person",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("full_name", sa.String(length=200), nullable=False),
        sa.Column("nationality", sa.String(length=60), nullable=False),
        sa.Column("birth_date", sa.Date(), nullable=False),
        sa.Column("is_foreign", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("document", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("passport_number", sa.String(length=40), nullable=True),
        sa.Column("passport_expires_on", sa.Date(), nullable=True),
        sa.Column("name_key", sa.String(length=200), nullable=False),
        sa.Column("document_key", sa.String(length=40), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["client_id"], ["client.id"], name="fk_person_client_id_client", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_person"),
        sa.UniqueConstraint("client_id", "document_key", name="uq_person_client_document"),
    )
    op.create_index("ix_person_client_id", "person", ["client_id"])
    op.add_column("ticket", sa.Column("client_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_ticket_client_id_client",
        "ticket",
        "client",
        ["client_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_ticket_client_id", "ticket", ["client_id"])
    op.add_column("ticket_passenger", sa.Column("person_id", sa.Uuid(), nullable=True))
    op.add_column("ticket_passenger", sa.Column("birth_date", sa.Date(), nullable=True))
    op.add_column(
        "ticket_passenger",
        sa.Column("is_foreign", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("ticket_passenger", sa.Column("passport_number", sa.String(length=40), nullable=True))
    op.add_column("ticket_passenger", sa.Column("passport_expires_on", sa.Date(), nullable=True))
    op.create_foreign_key(
        "fk_ticket_passenger_person_id_person",
        "ticket_passenger",
        "person",
        ["person_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_ticket_passenger_person_id_person", "ticket_passenger", type_="foreignkey")
    op.drop_column("ticket_passenger", "passport_expires_on")
    op.drop_column("ticket_passenger", "passport_number")
    op.drop_column("ticket_passenger", "is_foreign")
    op.drop_column("ticket_passenger", "birth_date")
    op.drop_column("ticket_passenger", "person_id")
    op.drop_index("ix_ticket_client_id", table_name="ticket")
    op.drop_constraint("fk_ticket_client_id_client", "ticket", type_="foreignkey")
    op.drop_column("ticket", "client_id")
    op.drop_index("ix_person_client_id", table_name="person")
    op.drop_table("person")
    op.drop_table("client")
