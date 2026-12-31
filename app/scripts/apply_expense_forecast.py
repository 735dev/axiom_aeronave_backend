"""Idempotent upgrade of an EXISTING database: tow price, catering amount and expense leg.

`python -m app.scripts.apply_expense_forecast`. The seed never overwrites a type that already
exists, so the three fields of the 30 December meeting and the help of the expense date are added here, next to the one they
belong with. A field that is already there, and every other field, is left as is.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.apply_aircraft_catalogs import FIELD_COLUMNS, _as_dict
from app.scripts.init import SeedReport
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.seed_loader import load_seeds
from app.utils.type_schema import normalize_fields

logger = logging.getLogger(__name__)

#: type -> (new field, field it goes after)
ADDED = {
    "operation": (("tow_unit_price", "tow_count"), ("catering_amount", "tow_lines")),
    "expense": (("leg", "expense_date"),),
}

#: type and field that gains a help text.
HELPED = ("expense", "expense_date")


async def _upgrade(session: AsyncSession, report: SeedReport) -> None:
    types = TicketTypeRepository(session)
    for definition in load_seeds().ticket_types:
        wanted = ADDED.get(definition["code"])
        record = await types.get_by_code(definition["code"]) if wanted else None
        if not wanted or record is None:
            continue
        seeds = {field["key"]: field for field in definition["fields"]}
        steps = {step.code for step in record.steps}
        rows = [_as_dict(f) for f in sorted(record.fields, key=lambda f: f.sort_order)]
        changed = False
        for key, after in wanted:
            keys = [row["key"] for row in rows]
            step = seeds[key].get("step_code")
            if key in keys or (step and step not in steps):
                continue
            row = {column: seeds[key].get(column) for column in FIELD_COLUMNS}
            row["read_only"] = bool(row.get("read_only"))
            rows.insert(keys.index(after) + 1 if after in keys else len(rows), row)
            report.add(f"{definition['code']}_{key}")
            changed = True
        for row in rows:
            # Only a help nobody wrote yet: the one an administrator edited stays.
            if (definition["code"], row["key"]) == HELPED and not row["help"]:
                row["help"] = seeds[row["key"]].get("help")
                report.add("expense_date_help")
                changed = True
        if changed:
            for index, row in enumerate(rows, start=1):
                row["sort_order"] = index
            await types.replace_collections(record, normalize_fields(rows), None, None)


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _upgrade(session, report)
    if report.total:
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.TICKET_TYPE,
                entity_id="expense-forecast",
                entity_label="Gastos previstos",
                summary="Agregó precio por remolque, monto del catering y tramo del gasto",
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
    print(f"expense forecast: {result.created or 'already applied'}")
