"""Gerencia General opens the operation. Administración seals it.

`python -m app.scripts.apply_operation_opening`. Idempotent.

The seed never rewrites a role or a ticket type that already exists. This script:

1. creates `operations.request` and `operations.seal` when they are missing;
2. grants the request to Gerencia General and Gerencia de Operaciones;
3. grants the seal only to Administración;
4. moves `tickets.create.operation` from Operaciones to Gerencia General;
5. marks the client-request fields with `operations.request`. Crew, FBO and the
   manifest stay on `operations.instruction`.

Do not re-run `apply_operations_create`: that script grants create back to Operaciones.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.config.tickets import (
    OPERATION_REQUEST_FIELDS,
    OPERATION_TYPE_CODE,
    PERM_OPERATION_REQUEST,
    PERM_OPERATION_SEAL,
)
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.permission import PermissionRepository
from app.repositories.role import RoleRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.init import SeedReport, _seed_permissions
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.seed_loader import load_seeds

logger = logging.getLogger(__name__)

CREATE_OPERATION = "tickets.create.operation"
GRANT = {
    "executive": (PERM_OPERATION_REQUEST, CREATE_OPERATION),
    "operations": (PERM_OPERATION_REQUEST,),
    "admin": (PERM_OPERATION_SEAL,),
}
REVOKE = {"operations": (CREATE_OPERATION,)}
DESCRIPTIONS = {
    "operations": (
        "Crea operaciones, consulta todo y firma el cierre.",
        "Completa la operación que abre Gerencia General.",
    ),
    "executive": (
        "Autoriza reparaciones, movilizaciones y el inicio de trabajos en aeronaves.",
        "Abre la operación con el requerimiento del cliente y autoriza el trabajo.",
    ),
    "admin": (
        "Consulta el reporte cerrado de cada operación.",
        "Valida comprobantes, verifica y rinde los gastos, factura y concilia el mes.",
    ),
}


async def _grant(session: AsyncSession, report: SeedReport) -> None:
    roles = RoleRepository(session)
    permissions = PermissionRepository(session)
    for role_code, codes in GRANT.items():
        role = await roles.get_by_code(role_code)
        if role is None:
            continue
        held = {item.code for item in role.permissions}
        extra = []
        for code in codes:
            if code in held:
                continue
            permission = await permissions.get_by_code(code)
            if permission is None:
                raise RuntimeError(f"Permission {code} was not created")
            extra.append(permission)
        if not extra:
            continue
        await roles.replace_permissions(role, [*role.permissions, *extra])
        report.add("role_grants")
    for role_code, codes in REVOKE.items():
        role = await roles.get_by_code(role_code)
        if role is None:
            continue
        kept = [item for item in role.permissions if item.code not in codes]
        if len(kept) == len(role.permissions):
            continue
        await roles.replace_permissions(role, kept)
        report.add("role_revokes")


async def _descriptions(session: AsyncSession, report: SeedReport) -> None:
    roles = RoleRepository(session)
    for code, (previous, nxt) in DESCRIPTIONS.items():
        role = await roles.get_by_code(code)
        if role is None or role.description != previous:
            continue
        role.description = nxt
        report.add("role_descriptions")
    await session.flush()


async def _request_fields(session: AsyncSession, report: SeedReport) -> None:
    record = await TicketTypeRepository(session).get_by_code(OPERATION_TYPE_CODE)
    if record is None:
        return
    changed = False
    for field in record.fields:
        if field.key not in OPERATION_REQUEST_FIELDS:
            continue
        if field.edit_permission == PERM_OPERATION_REQUEST:
            continue
        field.edit_permission = PERM_OPERATION_REQUEST
        changed = True
    if changed:
        await session.flush()
        report.add("request_fields")


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _seed_permissions(session, load_seeds(), report)
        await _grant(session, report)
        await _descriptions(session, report)
        await _request_fields(session, report)
        linked = await PermissionRepository(session).sync_superuser_roles()
        if linked:
            report.add("superuser_links", linked)
    if report.total:
        detail = ", ".join(f"{count} {kind}" for kind, count in sorted(report.created.items()))
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.ROLE,
                entity_id="operation-opening",
                entity_label="Apertura de la operación",
                summary=f"Gerencia General abre y Administración cierra: {detail}",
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
    print(f"operation opening: {result.created or 'already applied'}")
