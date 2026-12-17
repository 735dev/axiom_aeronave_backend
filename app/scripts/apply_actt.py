"""Add the real arrival and the ACTT figures to an existing database.

`python -m app.scripts.apply_actt`. Safe to repeat. The seed does not rewrite a
ticket type that already exists.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.models.ticket import TicketTypeField
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.init import SeedReport
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.seed_loader import load_seeds

logger = logging.getLogger(__name__)

OWNED = {
    "operation": frozenset(
        {"actual_arrival", "arrival_next_day", "operated_minutes", "actt"}
    ),
    "technical_report": frozenset({"operated_minutes", "actt"}),
}


def _specs() -> dict[str, dict[str, dict[str, Any]]]:
    found: dict[str, dict[str, dict[str, Any]]] = {}
    for item in load_seeds().ticket_types:
        keys = OWNED.get(item["code"])
        if keys is None:
            continue
        found[item["code"]] = {
            field["key"]: field for field in item["fields"] if field["key"] in keys
        }
    return found


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    specs = _specs()
    with without_audit():
        repo = TicketTypeRepository(session)
        for code, keys in OWNED.items():
            record = await repo.get_by_code(code)
            wanted = specs.get(code) or {}
            if record is None:
                continue
            present = {field.key: field for field in record.fields}
            for key in keys:
                spec = wanted.get(key)
                if spec is None:
                    continue
                current = present.get(key)
                if current is not None:
                    step = spec.get("step_code")
                    locked = bool(spec.get("read_only"))
                    if (
                        current.step_code != step
                        or bool(current.read_only) != locked
                        or current.help != spec.get("help")
                    ):
                        current.step_code = step
                        current.read_only = locked
                        current.help = spec.get("help")
                        current.sort_order = int(spec.get("sort_order") or 0)
                        report.add("actt_fields")
                    continue
                session.add(
                    TicketTypeField(
                        type_id=record.id,
                        key=key,
                        label=spec["label"],
                        type=spec["type"],
                        required=bool(spec.get("required")),
                        width=spec.get("width") or "half",
                        help=spec.get("help"),
                        read_only=bool(spec.get("read_only")),
                        step_code=spec.get("step_code"),
                        sort_order=int(spec.get("sort_order") or 0),
                    )
                )
                report.add("actt_fields")
        await session.flush()
    if report.total:
        detail = ", ".join(f"{count} {kind}" for kind, count in sorted(report.created.items()))
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.TICKET_TYPE,
                entity_id="actt",
                entity_label="ACTT",
                summary=f"Minutos operados y ACTT: {detail}",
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
    print(f"actt: {result.created or 'already applied'}")
