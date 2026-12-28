"""admin_status_grants

An upgrade script gave Administración the manual status of the flight and of the INAC permit
because it can edit them. The role ships without both, so they are taken back once.

Revision ID: c1a90e281229
Revises: b7d20e281228
Create Date: 2026-12-28 15:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "c1a90e281229"
down_revision: str | None = "b7d20e281228"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "DELETE FROM role_permission rp USING role r, permission p"
        " WHERE rp.role_id = r.id AND rp.permission_id = p.id AND r.code = 'admin'"
        " AND p.code IN ('tickets.status.operation', 'tickets.status.inac_permit')"
    )


def downgrade() -> None:
    """Nothing to restore: which databases held the grants is not recorded."""
