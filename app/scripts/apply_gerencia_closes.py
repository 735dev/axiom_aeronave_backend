"""Idempotent upgrade of an EXISTING database to the duties of the 10 December flow:
`python -m app.scripts.apply_gerencia_closes`.

1. pilot and copilot lose `operations.request` and `operations.instruction`: they adjust
   the route as flown, never the client request nor the dispatch instruction;
2. Gerencia General gains `operations.instruction` and `operations.seal`: it opens the
   operation and closes it;
3. Administración loses `operations.seal`.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.config.tickets import (
    PERM_OPERATION_INSTRUCTION,
    PERM_OPERATION_REQUEST,
    PERM_OPERATION_SEAL,
)
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.permission import PermissionRepository
from app.repositories.role import RoleRepository
from app.scripts.init import SeedReport
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.crew_link import FLIGHT_CREW

logger = logging.getLogger(__name__)

REVOKED: dict[str, tuple[str, ...]] = {
    **{code: (PERM_OPERATION_REQUEST, PERM_OPERATION_INSTRUCTION) for code in FLIGHT_CREW},
    "admin": (PERM_OPERATION_SEAL,),
}
GRANTED: dict[str, tuple[str, ...]] = {
    "executive": (PERM_OPERATION_INSTRUCTION, PERM_OPERATION_SEAL),
}

# ---------------------------------------------
#                 Actualización
# ---------------------------------------------


async def _revoke(roles: RoleRepository, report: SeedReport) -> None:
    for role_code, codes in sorted(REVOKED.items()):
        role = await roles.get_by_code(role_code)
        if role is None or not any(p.code in codes for p in role.permissions):
            continue
        await roles.replace_permissions(role, [p for p in role.permissions if p.code not in codes])
        report.add("role_revokes")


async def _grant(session: AsyncSession, roles: RoleRepository, report: SeedReport) -> None:
    permissions = PermissionRepository(session)
    for role_code, codes in sorted(GRANTED.items()):
        role = await roles.get_by_code(role_code)
        if role is None:
            continue
        held = {p.code for p in role.permissions}
        missing = []
        for code in codes:
            if code in held:
                continue
            permission = await permissions.get_by_code(code)
            if permission is None:
                raise RuntimeError(f"Permission {code} does not exist")
            missing.append(permission)
        if missing:
            await roles.replace_permissions(role, [*role.permissions, *missing])
            report.add("role_grants", len(missing))


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    roles = RoleRepository(session)
    with without_audit():
        await _revoke(roles, report)
        await _grant(session, roles, report)
    if report.total:
        detail = ", ".join(f"{count} {kind}" for kind, count in sorted(report.created.items()))
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.ROLE,
                entity_id="gerencia-closes",
                entity_label="Cierre por Gerencia General",
                summary=(
                    "Gerencia General cierra la operación; la tripulación solo ajusta "
                    f"la ruta volada: {detail}"
                ),
                actor=SYSTEM_ACTOR,
            )
        )
    return report


# ---------------------------------------------
#                Punto de entrada
# ---------------------------------------------


async def main() -> SeedReport:
    async with database.AsyncSessionFactory() as session:
        report = await run_upgrade(session)
        await session.commit()
    await database.close_db()
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = asyncio.run(main())
    print(f"gerencia closes: {result.created or 'already applied'}")
