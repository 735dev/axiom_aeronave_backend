"""expense_card_payment

The client's expense report keeps what was paid by credit card in its own columns, so the
expense needs that payment method. New databases get it from the seed.

Revision ID: b7d20e281228
Revises: af0354027b71
Create Date: 2026-12-28 12:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "b7d20e281228"
down_revision: str | None = "af0354027b71"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CARD = {"value": "card", "label": "Tarjeta de crédito"}

SELECT = sa.text(
    "SELECT f.id, f.options FROM ticket_type_field f"
    " JOIN ticket_type t ON t.id = f.type_id"
    " WHERE t.code = 'expense' AND f.key = 'payment_method'"
)
UPDATE = sa.text("UPDATE ticket_type_field SET options = :options WHERE id = :id").bindparams(
    sa.bindparam("options", type_=JSONB)
)


def upgrade() -> None:
    connection = op.get_bind()
    for id_, options in connection.execute(SELECT).all():
        current = list(options or [])
        if any(option["value"] == "card" for option in current):
            continue
        at = next((i for i, o in enumerate(current) if o["value"] == "other"), len(current))
        current.insert(at, CARD)
        connection.execute(UPDATE, {"id": id_, "options": current})


def downgrade() -> None:
    connection = op.get_bind()
    for id_, options in connection.execute(SELECT).all():
        kept = [option for option in options or [] if option["value"] != "card"]
        connection.execute(UPDATE, {"id": id_, "options": kept})
