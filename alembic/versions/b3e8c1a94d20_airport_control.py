"""airport control: controlled or uncontrolled

Revision ID: b3e8c1a94d20
Revises: a8c1e04d2b17
Create Date: 2026-12-01 13:10:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b3e8c1a94d20"
down_revision: str | None = "a8c1e04d2b17"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("catalog_item", sa.Column("control", sa.String(length=20), nullable=True))


def downgrade() -> None:
    op.drop_column("catalog_item", "control")
