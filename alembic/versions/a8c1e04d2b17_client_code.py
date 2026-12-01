"""client code assigned by the system

Revision ID: a8c1e04d2b17
Revises: b7d4e2a91c08
Create Date: 2026-12-01 12:00:00.000000
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "a8c1e04d2b17"
down_revision: str | None = "b7d4e2a91c08"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("client", sa.Column("code", sa.String(length=20), nullable=True))
    op.execute(
        """
        UPDATE client
        SET code = 'CL-' || lpad(numbered.n::text, 4, '0')
        FROM (
            SELECT id, row_number() OVER (ORDER BY created_at, id) AS n
            FROM client
        ) AS numbered
        WHERE client.id = numbered.id
        """
    )
    op.alter_column("client", "code", nullable=False)
    op.create_unique_constraint("uq_client_code", "client", ["code"])
    op.execute(
        """
        INSERT INTO ticket_counter (series, last_value)
        SELECT 'client', COALESCE((
            SELECT MAX(CAST(split_part(code, '-', 2) AS integer))
            FROM client
            WHERE code ~ '^CL-[0-9]+$'
        ), 0)
        ON CONFLICT (series) DO UPDATE
        SET last_value = GREATEST(ticket_counter.last_value, EXCLUDED.last_value)
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM ticket_counter WHERE series = 'client'")
    op.drop_constraint("uq_client_code", "client", type_="unique")
    op.drop_column("client", "code")
