"""Idempotent upgrade: the copilot is a role, not a second pilot.

`python -m app.scripts.apply_copilot_role`. A database created before this change has no
`copilot` role, and the operation field `copilot` still lists users of `pilot`. This adds
the role with the same permissions the pilot role has now, and points that field at
`users:copilot`. Repeating it changes nothing. No user is created.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.permission import PermissionRepository
from app.repositories.role import RoleRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.apply_aircraft_catalogs import _as_dict
from app.scripts.init import SeedReport
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.type_schema import normalize_fields

logger = logging.getLogger(__name__)

ROLE_CODE = "copilot"
OPERATION_TYPE = "operation"
FALLBACK_PERMISSIONS = (
    "tickets.view",
    "tickets.create",
    "tickets.edit",
    "notifications.view",
    "tickets.sign",
    "operations.crew",
    "operations.ground",
)


async def _ensure_role(session: AsyncSession, report: SeedReport) -> None:
    roles = RoleRepository(session)
    if await roles.get_by_code(ROLE_CODE):
        return
    pilot = await roles.get_by_code("pilot")
    codes = [item.code for item in pilot.permissions] if pilot else list(FALLBACK_PERMISSIONS)
    found = await PermissionRepository(session).by_codes(codes)
    missing = [code for code in codes if code not in found]
    if missing:
        raise RuntimeError(f"Copilot role is missing permissions: {missing}")
    await roles.create_with_permissions(
        {
            "code": ROLE_CODE,
            "name": "Copiloto",
            "description": "Segundo de la tripulación fija de una aeronave.",
            "is_system": False,
            "is_active": True,
            "has_all_permissions": False,
        },
        [found[code] for code in codes],
    )
    report.add("copilot_role")


async def _point_operation_field(session: AsyncSession, report: SeedReport) -> None:
    types = TicketTypeRepository(session)
    record = await types.get_by_code(OPERATION_TYPE)
    if record is None:
        return
    current = sorted(record.fields, key=lambda field: field.sort_order)
    rows = {field.key: _as_dict(field) for field in current}
    wanted: dict[str, Any] = {"catalog": "users:copilot"}
    field = rows.get("copilot")
    if field is None or all(field.get(column) == value for column, value in wanted.items()):
        return
    field.update(wanted)
    await types.replace_collections(
        record, normalize_fields([rows[item.key] for item in current]), None, None
    )
    report.add("operation_copilot_field")


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _ensure_role(session, report)
        await _point_operation_field(session, report)
    if report.total:
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.ROLE,
                entity_id="copilot-role",
                entity_label="Copiloto",
                summary="Rol Copiloto y tripulación de la operación ligada a ese rol",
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
    print(f"copilot role: {result.created or 'already applied'}")
