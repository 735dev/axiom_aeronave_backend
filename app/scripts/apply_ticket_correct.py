"""Grant the ticket correction permission on an EXISTING database.

`python -m app.scripts.apply_ticket_correct`

The seed never overwrites a role that already exists. This script is safe to repeat:

1. creates `tickets.correct` when it is missing;
2. grants it to Gerencia General (`executive`);
3. gives it to every role that holds the whole catalog (superuser).

Other roles stay as they are. Assigning the permission later is done from Roles.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.permission import PermissionRepository
from app.repositories.role import RoleRepository
from app.scripts.init import SeedReport, _seed_permissions
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.seed_loader import load_seeds

logger = logging.getLogger(__name__)

PERMISSION = "tickets.correct"
GRANTED_ROLES = ("executive",)


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _seed_permissions(session, load_seeds(), report)
        permission = await PermissionRepository(session).get_by_code(PERMISSION)
        if permission is None:
            raise RuntimeError(f"Permission {PERMISSION} was not created")
        roles = RoleRepository(session)
        for code in GRANTED_ROLES:
            role = await roles.get_by_code(code)
            if role is None or any(item.code == PERMISSION for item in role.permissions):
                continue
            await roles.replace_permissions(role, [*role.permissions, permission])
            report.add("role_grants")
        added = await PermissionRepository(session).sync_superuser_roles()
        if added:
            report.add("superuser_links", added)
    if report.total:
        detail = ", ".join(f"{count} {kind}" for kind, count in sorted(report.created.items()))
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.ROLE,
                entity_id="ticket-correct",
                entity_label="Corregir un ticket",
                summary=f"Permiso para corregir estado y datos: {detail}",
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
    print(f"ticket correct: {result.created or 'already applied'}")
