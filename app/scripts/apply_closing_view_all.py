"""Idempotent upgrade of an EXISTING database to per-role duties in the closing summary:
`python -m app.scripts.apply_closing_view_all`.

1. creates the permission `closing.view_all` when missing (the superuser gets it too);
2. grants it to Administración and Gerencia General. Any other role sees only its own duties.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.config.tickets import PERM_CLOSING_VIEW_ALL
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.permission import PermissionRepository
from app.repositories.role import RoleRepository
from app.scripts.init import SeedReport, _seed_permissions
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.seed_loader import load_seeds

logger = logging.getLogger(__name__)

GRANTED_ROLES = ("admin", "executive")


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _seed_permissions(session, load_seeds(), report)
        permissions = PermissionRepository(session)
        permission = await permissions.get_by_code(PERM_CLOSING_VIEW_ALL)
        if permission is None:
            raise RuntimeError(f"Permission {PERM_CLOSING_VIEW_ALL} was not created")
        linked = await permissions.sync_superuser_roles()
        if linked:
            report.add("superuser_links", linked)
        roles = RoleRepository(session)
        for code in GRANTED_ROLES:
            role = await roles.get_by_code(code)
            if role is None or any(p.code == PERM_CLOSING_VIEW_ALL for p in role.permissions):
                continue
            await roles.replace_permissions(role, [*role.permissions, permission])
            report.add("role_grants")
    if report.total:
        detail = ", ".join(f"{count} {kind}" for kind, count in sorted(report.created.items()))
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.ROLE,
                entity_id="closing-view-all-permission",
                entity_label="Deberes por rol en el cierre",
                summary=f"Avance del cierre filtrado por rol: {detail}",
                actor=SYSTEM_ACTOR,
            )
        )
    return report


async def main() -> SeedReport:
    async with database.AsyncSessionFactory() as session:
        report = await run_upgrade(session)
        await session.commit()
    await database.close_db()
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = asyncio.run(main())
    print(f"closing view_all permission: {result.created or 'already applied'}")
