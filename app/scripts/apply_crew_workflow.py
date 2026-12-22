"""Update flight-role fields on an existing database; safe to repeat locally."""

from __future__ import annotations

import asyncio

from app.config import database
from app.models.ticket import TicketTypeField, TicketTypeStep
from app.repositories.permission import PermissionRepository
from app.repositories.role import RoleRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.init import SeedReport, _seed_permissions, load_seeds
from app.utils.audit_context import without_audit

FIELD_KEYS = {
    "operation": {
        "leg_alternates",
        "fuel_slip_file",
        "fuel_quantity",
        "off_base",
        "off_base_fuel_liters",
        "off_base_fuel_entries",
        "off_base_catering",
        "off_base_fuel_file",
        "crew_inspection",
        "preflight_findings",
        "preflight_detail",
        "preflight_ata_chapter",
        "preflight_maintenance_note",
        "preflight_airworthy",
    },
    "expense": {"payment_method", "payment_proof"},
    "technical_report": {"ata_chapter", "ata_failure_code"},
}
FIELD_ATTRIBUTES = (
    "label",
    "type",
    "required",
    "width",
    "help",
    "options",
    "catalog",
    "read_only",
    "role",
    "depends_on",
    "view_permission",
    "edit_permission",
    "step_code",
    "sort_order",
)
DEFAULTS = {"required": False, "width": "full", "read_only": False, "sort_order": 0}


async def run(session) -> SeedReport:
    report = SeedReport()
    seeds = load_seeds()
    with without_audit():
        await _seed_permissions(session, seeds, report)
        roles = RoleRepository(session)
        permission = await PermissionRepository(session).get_by_code("catalogs.airports.manage")
        for code in ("pilot", "copilot"):
            role = await roles.get_by_code(code)
            if role and permission and not any(p.code == permission.code for p in role.permissions):
                await roles.replace_permissions(role, [*role.permissions, permission])
                report.add("airport_grants")
        for spec in seeds.ticket_types:
            keys = FIELD_KEYS.get(spec["code"])
            if not keys:
                continue
            ticket_type = await TicketTypeRepository(session).get_by_code(spec["code"])
            if ticket_type is None:
                continue
            fields = {field.key: field for field in ticket_type.fields}
            for field in spec["fields"]:
                if field["key"] not in keys:
                    continue
                values = {key: field.get(key, DEFAULTS.get(key)) for key in FIELD_ATTRIBUTES}
                existing = fields.get(field["key"])
                if existing is None:
                    session.add(TicketTypeField(type_id=ticket_type.id, key=field["key"], **values))
                    report.add("fields_added")
                elif any(getattr(existing, key) != value for key, value in values.items()):
                    for key, value in values.items():
                        setattr(existing, key, value)
                    report.add("fields_updated")
            if spec["code"] != "operation":
                continue
            existing_steps = {step.code: step for step in ticket_type.steps}
            for step in spec["steps"]:
                current = existing_steps.get(step["code"])
                if current is None and step["code"] in ("preflight", "preflight_clearance"):
                    role = await roles.get_by_code(step["role_code"])
                    session.add(
                        TicketTypeStep(
                            type_id=ticket_type.id,
                            code=step["code"],
                            name=step["name"],
                            role_id=role.id,
                            required=False,
                            sort_order=step["sort_order"],
                        )
                    )
                    report.add("steps_added")
                elif current is not None and current.sort_order != step["sort_order"]:
                    current.sort_order = step["sort_order"]
                    report.add("steps_reordered")
        await session.flush()
    return report


async def main():
    async with database.AsyncSessionFactory() as session:
        report = await run(session)
        await session.commit()
    await database.close_db()
    return report


if __name__ == "__main__":
    print(asyncio.run(main()).created)
