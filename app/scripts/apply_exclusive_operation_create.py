"""Only Gerencia General and Superusuario may create an operation.

`python -m app.scripts.apply_exclusive_operation_create`. Idempotent.

The seed never rewrites a role that already exists, and a user grant sits on top of
the role. This script:

1. ensures `tickets.create.operation` exists;
2. grants it to Gerencia General;
3. removes it from every other role (Superusuario keeps it through has_all_permissions);
4. drops a user grant of that permission on anyone else, and a user revoke of it on
   Gerencia General or Superusuario.

The global `tickets.create` grant stays. It no longer opens an operation.
Do not re-run `apply_operations_create`: that script grants create back to Operaciones.
Re-running this script puts the permission back on Gerencia General and Superusuario only.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.config.tickets import OPERATION_TYPE_CODE
from app.models.access import AppUser, Role, UserPermissionOverride
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.permission import PermissionRepository
from app.repositories.role import RoleRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.init import SeedReport
from app.utils.audit_context import SYSTEM_ACTOR, without_audit

logger = logging.getLogger(__name__)

CREATE_OPERATION = "tickets.create.operation"
KEEPER_ROLE = "executive"


def _keeps(role: Role) -> bool:
    return role.code == KEEPER_ROLE or bool(role.has_all_permissions)


async def _ensure_permission(session: AsyncSession) -> None:
    record = await TicketTypeRepository(session).get_by_code(OPERATION_TYPE_CODE)
    name = record.name if record is not None else "Operación aérea"
    await PermissionRepository(session).add_derived(
        CREATE_OPERATION, f"Crear · {name}", f"Solo para el tipo {name}"
    )


async def _roles(session: AsyncSession, report: SeedReport) -> None:
    roles = RoleRepository(session)
    permissions = PermissionRepository(session)
    permission = await permissions.get_by_code(CREATE_OPERATION)
    if permission is None:
        raise RuntimeError(f"Permission {CREATE_OPERATION} was not created")
    listed = list((await session.execute(select(Role))).scalars().all())
    for role in listed:
        held = {item.code for item in role.permissions}
        if _keeps(role):
            if CREATE_OPERATION in held:
                continue
            await roles.replace_permissions(role, [*role.permissions, permission])
            report.add("role_grants")
            continue
        if CREATE_OPERATION not in held:
            continue
        kept = [item for item in role.permissions if item.code != CREATE_OPERATION]
        await roles.replace_permissions(role, kept)
        report.add("role_revokes")


async def _user_overrides(session: AsyncSession, report: SeedReport) -> None:
    permission = await PermissionRepository(session).get_by_code(CREATE_OPERATION)
    if permission is None:
        return
    rows = (
        await session.execute(
            select(UserPermissionOverride, Role)
            .join(AppUser, AppUser.id == UserPermissionOverride.user_id)
            .join(Role, Role.id == AppUser.role_id)
            .where(UserPermissionOverride.permission_id == permission.id)
        )
    ).all()
    for override, role in rows:
        keeper = _keeps(role)
        if override.effect == "grant" and not keeper:
            await session.delete(override)
            report.add("user_grants_removed")
        elif override.effect == "revoke" and keeper:
            await session.delete(override)
            report.add("user_revokes_cleared")
    await session.flush()


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _ensure_permission(session)
        await _roles(session, report)
        await _user_overrides(session, report)
        linked = await PermissionRepository(session).sync_superuser_roles()
        if linked:
            report.add("superuser_links", linked)
    if report.total:
        detail = ", ".join(f"{count} {kind}" for kind, count in sorted(report.created.items()))
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.ROLE,
                entity_id="exclusive-operation-create",
                entity_label="Quién abre la operación",
                summary=f"Solo Gerencia General y Superusuario crean la operación: {detail}",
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
    print(f"exclusive operation create: {result.created or 'already applied'}")
