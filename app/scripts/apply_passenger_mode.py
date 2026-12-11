"""Add the exclusive passenger mode to an operation type that already exists.

`python -m app.scripts.apply_passenger_mode`. The seed does not overwrite a
type that already exists. Idempotent. Open tickets keep their payload until
someone chooses counts or the list.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.apply_aircraft_catalogs import _as_dict
from app.scripts.init import SeedReport
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.seed_loader import load_seeds
from app.utils.type_schema import normalize_fields

logger = logging.getLogger(__name__)

OPERATION = "operation"


async def _upgrade(session: AsyncSession, report: SeedReport) -> None:
    seed = next(item for item in load_seeds().ticket_types if item["code"] == OPERATION)
    wanted = next(field for field in seed["fields"] if field["key"] == "passenger_mode")
    types = TicketTypeRepository(session)
    record = await types.get_by_code(OPERATION)
    if record is None:
        return
    rows = [_as_dict(field) for field in record.fields]
    if any(row["key"] == "passenger_mode" for row in rows):
        return
    rows.append(dict(wanted))
    await types.replace_collections(record, normalize_fields(rows), None, None)
    report.add("passenger_mode")


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _upgrade(session, report)
    if report.total:
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.TICKET_TYPE,
                entity_id="passenger-mode",
                entity_label="Modo de personas",
                summary="La operación indica las personas por cantidades o por lista",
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
    print(f"passenger mode: {result.created or 'already applied'}")
