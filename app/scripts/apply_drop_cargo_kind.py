"""Drop "Qué se transporta" from an operation form that already exists.

`python -m app.scripts.apply_drop_cargo_kind`. Safe to repeat.

The service type already says whether the flight carries people or cargo.
The seed does not remove a field from a type that was created earlier.
Stored values on old tickets stay in the payload and are no longer shown.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import delete, select

from app.config import database
from app.models.ticket import TicketType, TicketTypeField
from app.scripts.init import SeedReport
from app.utils.audit_context import without_audit

logger = logging.getLogger(__name__)

FIELD = "cargo_kind"


async def run(session) -> SeedReport:
    report = SeedReport()
    with without_audit():
        type_ids = select(TicketType.id).where(TicketType.code == "operation")
        result = await session.execute(
            delete(TicketTypeField).where(
                TicketTypeField.type_id.in_(type_ids),
                TicketTypeField.key == FIELD,
            )
        )
        removed = int(result.rowcount or 0)
        if removed:
            report.add("fields", removed)
    return report


async def main() -> SeedReport:
    async with database.AsyncSessionFactory() as session:
        report = await run(session)
        await session.commit()
    await database.close_db()
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = asyncio.run(main())
    print(f"drop cargo kind: {result.created or 'already applied'}")
