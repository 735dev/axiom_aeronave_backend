"""Let an operation carry general files from the moment it is opened.

`python -m app.scripts.apply_operation_attachments`. Safe to repeat.

Seeds do not add a field to a type that already exists. Without this field,
a file uploaded with no field key is stored as the dangerous-goods authorization.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select

from app.config import database
from app.models.ticket import TicketType, TicketTypeField
from app.scripts.init import SeedReport
from app.utils.audit_context import without_audit

logger = logging.getLogger(__name__)

FIELD_KEY = "attachments"


async def run(session) -> SeedReport:
    report = SeedReport()
    with without_audit():
        record = (
            await session.execute(select(TicketType).where(TicketType.code == "operation"))
        ).scalar_one_or_none()
        if record is None or any(field.key == FIELD_KEY for field in record.fields):
            return report
        session.add(
            TicketTypeField(
                type_id=record.id,
                key=FIELD_KEY,
                label="Adjuntos",
                type="file",
                required=False,
                width="full",
                help=(
                    "Fotos o PDF de la solicitud, la autorización o cualquier soporte. "
                    "Se guardan con la operación desde que se abre."
                ),
                edit_permission="operations.request",
                sort_order=22,
            )
        )
        report.add("fields", 1)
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
    print(f"operation attachments: {result.created or 'already applied'}")
