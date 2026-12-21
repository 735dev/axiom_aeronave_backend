"""Idempotent upgrade of an EXISTING database: the flight crew no longer moves a ticket's
status by hand. `python -m app.scripts.apply_crew_own_duties`.

Revokes `tickets.status` (and its per-type codes) from pilot and copilot. They keep
`tickets.edit`: the service limits it to the fields and steps of their own role.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.config.tickets import PERM_STATUS
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.role import RoleRepository
from app.scripts.init import SeedReport
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.crew_link import FLIGHT_CREW

logger = logging.getLogger(__name__)


def _is_status(code: str) -> bool:
    return code == PERM_STATUS or code.startswith(f"{PERM_STATUS}.")


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        roles = RoleRepository(session)
        for code in sorted(FLIGHT_CREW):
            role = await roles.get_by_code(code)
            if role is None or not any(_is_status(p.code) for p in role.permissions):
                continue
            await roles.replace_permissions(
                role, [p for p in role.permissions if not _is_status(p.code)]
            )
            report.add("role_revokes")
    if report.total:
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.ROLE,
                entity_id="crew-own-duties",
                entity_label="Tripulación: solo sus deberes",
                summary=f"Piloto y copiloto sin cambio manual de estado ({report.total} rol(es))",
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
    print(f"crew own duties: {result.created or 'already applied'}")
