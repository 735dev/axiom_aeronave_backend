"""Put each operation field on the role that fills it.

`python -m app.scripts.apply_operation_flow`. The seed does not overwrite a type
that already exists. This moves the dispatch fields to Operaciones, the
aircraft availability to Mantenimiento, and the expense rendering to
Administración. «En curso» follows the crew step only. AVSEC's signature stays
on the type and is demanded only when the flight goes through an FBO.

Idempotent. Tickets already opened keep their decisions.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.role import RoleRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.apply_aircraft_catalogs import _as_dict
from app.scripts.init import SeedReport
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.seed_loader import load_seeds
from app.utils.type_schema import normalize_fields, normalize_statuses, normalize_steps

logger = logging.getLogger(__name__)

OPERATION = "operation"


def _seed() -> dict[str, Any]:
    return next(item for item in load_seeds().ticket_types if item["code"] == OPERATION)


async def _role_id(roles: RoleRepository, code: str | None):
    if not code:
        return None
    role = await roles.get_by_code(code)
    if role is None:
        raise RuntimeError(f"Operation step points to unknown role {code}")
    return role.id


def _same_steps(current: list[Any], wanted: list[dict[str, Any]]) -> bool:
    have = [
        (step.code, step.name, step.role_id, step.required, step.requires_signature)
        for step in current
    ]
    need = [
        (step["code"], step["name"], step["role_id"], step["required"], step["requires_signature"])
        for step in wanted
    ]
    return have == need


async def _upgrade(session: AsyncSession, report: SeedReport) -> None:
    seed = _seed()
    types, roles = TicketTypeRepository(session), RoleRepository(session)
    record = await types.get_by_code(OPERATION)
    if record is None:
        return
    wanted_fields = {field["key"]: field for field in seed["fields"]}
    current = sorted(record.fields, key=lambda field: field.sort_order)
    rows = [_as_dict(field) for field in current]
    fields_changed = False
    for row in rows:
        source = wanted_fields.get(row["key"])
        if source is None:
            continue
        if row.get("step_code") != source.get("step_code") or row.get("help") != source.get("help"):
            row["step_code"] = source.get("step_code")
            row["help"] = source.get("help")
            fields_changed = True
    if fields_changed:
        await types.replace_collections(record, normalize_fields(rows), None, None)
        report.add("operation_fields")

    steps = []
    for item in seed["steps"]:
        steps.append({**item, "role_id": await _role_id(roles, item.get("role_code"))})
    wanted_steps = normalize_steps(steps)
    if not _same_steps(list(record.steps), wanted_steps):
        await types.replace_collections(record, None, None, wanted_steps)
        report.add("operation_steps")

    statuses = normalize_statuses(seed["statuses"])
    by_code = {status["code"]: status for status in statuses}
    rules_changed = False
    for status in record.statuses:
        wanted = by_code.get(status.code)
        if wanted is None:
            continue
        if status.advance_rules != wanted["advance_rules"]:
            status.advance_rules = wanted["advance_rules"]
            flag_modified(status, "advance_rules")
            rules_changed = True
    if rules_changed:
        report.add("operation_status")


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _upgrade(session, report)
    if report.total:
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.TICKET_TYPE,
                entity_id="operation-flow",
                entity_label="Flujo de la operación",
                summary="Cada paso de la operación quedó en el cargo que lo llena",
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
    print(f"operation flow: {result.created or 'already applied'}")
