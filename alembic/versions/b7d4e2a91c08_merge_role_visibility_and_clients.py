"""merge role visibility and clients

Revision ID: b7d4e2a91c08
Revises: f1a9c3e70b21, c4e91a07b6d3
Create Date: 2026-11-30 17:00:00.000000
"""
from __future__ import annotations

from collections.abc import Sequence

revision: str = "b7d4e2a91c08"
down_revision: str | Sequence[str] | None = ("f1a9c3e70b21", "c4e91a07b6d3")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
