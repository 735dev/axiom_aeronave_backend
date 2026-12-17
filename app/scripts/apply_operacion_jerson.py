"""Idempotent upgrade of an EXISTING database for the operation rules.

`python -m app.scripts.apply_operacion_jerson`. Safe to repeat.

The seed does not rewrite a ticket type that already exists, and it does not refresh
`service_types`. This script:

1. creates the service `baggage` (Cosas) and writes each service's regimes into `extra`;
2. puts Cosas on the operation's `service_type` options;
3. adds `return_airport`, `animal_permit` and `inac_permit_file` when they are missing;
4. copies `runway_length_m` onto the seeded airports.

Run the migration that adds `catalog_item.runway_length_m` first.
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
from app.repositories.catalog import CatalogItemRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.init import SeedReport
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.seed_loader import load_seeds

logger = logging.getLogger(__name__)

OPERATION = "operation"
OWNED_FIELDS = frozenset({"service_type", "return_airport", "animal_permit", "inac_permit_file"})


def _operation_fields() -> dict[str, dict[str, Any]]:
    operation = next(item for item in load_seeds().ticket_types if item["code"] == OPERATION)
    return {field["key"]: field for field in operation["fields"] if field["key"] in OWNED_FIELDS}


async def _services(session: AsyncSession, report: SeedReport) -> None:
    repo = CatalogItemRepository(session)
    for item in load_seeds().catalogs["service_types"]:
        current = await repo.get_by_catalog_code("service_types", item["code"])
        if current is None:
            await repo.create(
                {
                    "catalog": "service_types",
                    "code": item["code"],
                    "name": item["name"],
                    "extra": item.get("extra"),
                    "is_system": item.get("is_system", False),
                    "is_active": True,
                    "sort_order": item.get("sort_order", 0),
                }
            )
            report.add("service_types")
            continue
        changed: dict[str, Any] = {}
        if current.name != item["name"]:
            changed["name"] = item["name"]
        if (current.extra or None) != (item.get("extra") or None):
            changed["extra"] = item.get("extra")
        if current.sort_order != item.get("sort_order", 0):
            changed["sort_order"] = item.get("sort_order", 0)
        if not current.is_active:
            changed["is_active"] = True
        if changed:
            await repo.update(current.id, changed)
            report.add("service_types")


async def _airports(session: AsyncSession, report: SeedReport) -> None:
    repo = CatalogItemRepository(session)
    for item in load_seeds().catalogs["airports"]:
        if "runway_length_m" not in item:
            continue
        current = await repo.get_by_catalog_code("airports", item["code"])
        if current is None or current.runway_length_m == item["runway_length_m"]:
            continue
        await repo.update(current.id, {"runway_length_m": item["runway_length_m"]})
        report.add("runway_length_m")


async def _fields(session: AsyncSession, report: SeedReport) -> None:
    record = await TicketTypeRepository(session).get_by_code(OPERATION)
    if record is None:
        return
    present = {field.key: field for field in record.fields}
    specs = _operation_fields()
    service = present.get("service_type")
    spec = specs.get("service_type")
    if service is not None and spec is not None:
        wanted_type = spec["type"]
        wanted_catalog = spec.get("catalog")
        wanted_options = spec.get("options")
        if (
            service.type != wanted_type
            or service.catalog != wanted_catalog
            or service.options != wanted_options
        ):
            service.type = wanted_type
            service.catalog = wanted_catalog
            service.options = wanted_options
            report.add("service_type_options")
        if service.help != spec.get("help"):
            service.help = spec.get("help")
            report.add("service_type_options")
    for key in ("return_airport", "animal_permit", "inac_permit_file"):
        spec = specs.get(key)
        if spec is None or key in present:
            continue
        session.add(
            TicketTypeField(
                type_id=record.id,
                key=key,
                label=spec["label"],
                type=spec["type"],
                required=bool(spec.get("required")),
                width=spec.get("width") or "full",
                help=spec.get("help"),
                options=spec.get("options"),
                catalog=spec.get("catalog"),
                depends_on=spec.get("depends_on"),
                edit_permission=spec.get("edit_permission") or "operations.request",
                sort_order=int(spec.get("sort_order") or 0),
            )
        )
        report.add("operation_fields")
    await session.flush()


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _services(session, report)
        await _airports(session, report)
        await _fields(session, report)
    if report.total:
        detail = ", ".join(f"{count} {kind}" for kind, count in sorted(report.created.items()))
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.TICKET_TYPE,
                entity_id="operacion-jerson",
                entity_label="Reglas de la operación",
                summary=f"Servicios, aeropuerto de vuelta y pista: {detail}",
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
    print(f"operacion: {result.created or 'already applied'}")
