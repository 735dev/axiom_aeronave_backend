"""Idempotent upgrade of an EXISTING database to expiring operations:
`python -m app.scripts.apply_operation_expiry`.

1. adds the status «Expirada» to the operation type when missing;
2. creates `operations.reschedule` and grants it to Gerencia General (and the superuser).
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.config.tickets import OPERATION_EXPIRED, OPERATION_TYPE_CODE, PERM_OPERATION_RESCHEDULE
from app.models.ticket import TicketTypeStatus
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.permission import PermissionRepository
from app.repositories.role import RoleRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.init import SeedReport, _seed_permissions
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.seed_loader import load_seeds

logger = logging.getLogger(__name__)

GRANTED_ROLES = ("executive",)

# ---------------------------------------------
#                 Actualización
# ---------------------------------------------


async def _add_status(session: AsyncSession, report: SeedReport) -> None:
    seeds = load_seeds()
    seed = next(item for item in seeds.ticket_types if item["code"] == OPERATION_TYPE_CODE)
    wanted = next(item for item in seed["statuses"] if item["code"] == OPERATION_EXPIRED)
    record = await TicketTypeRepository(session).get_by_code(OPERATION_TYPE_CODE)
    if record is None or any(s.code == OPERATION_EXPIRED for s in record.statuses):
        return
    session.add(
        TicketTypeStatus(
            type_id=record.id,
            code=wanted["code"],
            name=wanted["name"],
            color=wanted["color"],
            sort_order=max((s.sort_order for s in record.statuses), default=0) + 1,
            is_initial=False,
            is_final=False,
            counts_as_committed=False,
        )
    )
    await session.flush()
    report.add("operation_status")


async def _grant(session: AsyncSession, report: SeedReport) -> None:
    await _seed_permissions(session, load_seeds(), report)
    permissions = PermissionRepository(session)
    permission = await permissions.get_by_code(PERM_OPERATION_RESCHEDULE)
    if permission is None:
        raise RuntimeError(f"Permission {PERM_OPERATION_RESCHEDULE} was not created")
    linked = await permissions.sync_superuser_roles()
    if linked:
        report.add("superuser_links", linked)
    roles = RoleRepository(session)
    for code in GRANTED_ROLES:
        role = await roles.get_by_code(code)
        if role is None or any(p.code == PERM_OPERATION_RESCHEDULE for p in role.permissions):
            continue
        await roles.replace_permissions(role, [*role.permissions, permission])
        report.add("role_grants")


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _add_status(session, report)
        await _grant(session, report)
    if report.total:
        detail = ", ".join(f"{count} {kind}" for kind, count in sorted(report.created.items()))
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.TICKET_TYPE,
                entity_id="operation-expiry",
                entity_label="Operaciones expiradas",
                summary=f"Estado Expirada y reprogramación por Gerencia: {detail}",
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
    print(f"operation expiry: {result.created or 'already applied'}")
