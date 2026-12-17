"""There is no operations desk. Captain and copilot do that work.

`python -m app.scripts.apply_drop_operations_role`. Idempotent.

1. gives the pilot and the copilot the instruction and the request of an operation;
2. moves ticket types, steps and open assignments off the operations role onto the pilot;
3. points notices that named that role at the pilot;
4. deactivates whoever still held the role (they are not turned into an active captain);
5. deletes the role.

A person who really flies is reactivated afterwards as Piloto or Copiloto.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.models.access import AppUser, Role
from app.models.notification import NotificationAudience
from app.models.ticket import Ticket, TicketType, TicketTypeStep
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.permission import PermissionRepository
from app.repositories.role import RoleRepository
from app.scripts.init import SeedReport
from app.utils.audit_context import SYSTEM_ACTOR, without_audit

logger = logging.getLogger(__name__)

ROLE = "operations"
CREW = ("pilot", "copilot")
GRANTED = (
    "operations.instruction",
    "operations.request",
    "catalogs.view",
    "analytics.view",
    "clients.view",
    "persons.view",
    "persons.manage",
    "passengers.view",
    "invoices.view",
    "calendar.view",
    "calendar.manage",
)


async def _grant_crew(session: AsyncSession, report: SeedReport) -> None:
    roles = RoleRepository(session)
    permissions = PermissionRepository(session)
    found = await permissions.by_codes(list(GRANTED))
    for code in CREW:
        role = await roles.get_by_code(code)
        if role is None:
            continue
        held = {item.code for item in role.permissions}
        extra = [found[item] for item in GRANTED if item not in held and item in found]
        if not extra:
            continue
        await roles.replace_permissions(role, [*role.permissions, *extra])
        report.add("crew_grants")


async def _retarget(session: AsyncSession, report: SeedReport, old_id, pilot_id) -> None:
    types = await session.execute(
        update(TicketType)
        .where(TicketType.default_role_id == old_id)
        .values(default_role_id=pilot_id)
    )
    steps = await session.execute(
        update(TicketTypeStep)
        .where(TicketTypeStep.role_id == old_id)
        .values(role_id=pilot_id)
    )
    tickets = await session.execute(
        update(Ticket)
        .where(Ticket.assigned_role_id == old_id)
        .values(assigned_role_id=pilot_id)
    )
    report.add("retargeted", (types.rowcount or 0) + (steps.rowcount or 0) + (tickets.rowcount or 0))

    already = select(NotificationAudience.notification_id).where(
        NotificationAudience.role_id == pilot_id
    )
    await session.execute(
        delete(NotificationAudience).where(
            NotificationAudience.role_id == old_id,
            NotificationAudience.notification_id.in_(already),
        )
    )
    moved = await session.execute(
        update(NotificationAudience)
        .where(NotificationAudience.role_id == old_id)
        .values(role_id=pilot_id)
    )
    report.add("notices", moved.rowcount or 0)


async def _deactivate_holders(session: AsyncSession, report: SeedReport, old_id, pilot_id) -> None:
    now = datetime.now(timezone.utc)
    holders = await session.execute(select(AppUser).where(AppUser.role_id == old_id))
    for user in holders.scalars():
        user.role_id = pilot_id
        user.is_active = False
        user.tokens_valid_after = now
        report.add("deactivated_users")
    await session.flush()


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    roles = RoleRepository(session)
    with without_audit():
        await _grant_crew(session, report)
        old = await roles.get_by_code(ROLE)
        pilot = await roles.get_by_code("pilot")
        if old is None or pilot is None:
            return report
        await _retarget(session, report, old.id, pilot.id)
        await _deactivate_holders(session, report, old.id, pilot.id)
        await session.delete(old)
        await session.flush()
        report.add("role_removed")
    await AuditEventRepository(session).append(
        AuditEntry(
            action=AuditAction.DELETE,
            entity=AuditEntity.ROLE,
            entity_id=ROLE,
            entity_label="Gerencia de Operaciones",
            summary="El rol de operaciones se eliminó: la operación la hacen capitán y copiloto",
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
    print(f"operations role: {result.created or 'already applied'}")
