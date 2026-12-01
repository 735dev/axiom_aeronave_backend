"""Idempotent upgrade of an EXISTING operation form.

`python -m app.scripts.apply_operation_instruction`. The seed never overwrites a
type that already exists. This adds the age-group counts, the boarding lines and
the dangerous-goods description, and refreshes the stop and goods help. Tickets
already saved are not rewritten.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.apply_aircraft_catalogs import _as_dict
from app.scripts.apply_reunion_aerea import upgrade_operation_fields
from app.scripts.init import SeedReport
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.type_schema import normalize_fields

logger = logging.getLogger(__name__)

OPERATION_TYPE = "operation"


async def _upgrade(session: AsyncSession, report: SeedReport) -> None:
    types = TicketTypeRepository(session)
    record = await types.get_by_code(OPERATION_TYPE)
    if record is None:
        return
    current = sorted(record.fields, key=lambda field: field.sort_order)
    rows = {field.key: _as_dict(field) for field in current}
    desired = normalize_fields(upgrade_operation_fields(rows))
    if normalize_fields([_as_dict(field) for field in current]) == desired:
        return
    await types.replace_collections(record, desired, None, None)
    report.add("operation_instruction_fields")


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _upgrade(session, report)
    if report.total:
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.TICKET_TYPE,
                entity_id="operation-instruction",
                entity_label="Instrucción de la operación",
                summary="La operación queda en orden de vuelo: aeronave, personas, ruta y después la carga",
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
    print(f"operation instruction: {result.created or 'already applied'}")
