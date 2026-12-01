"""What the 30 Nov 2026 room asked for, on a database that already exists.

`python -m app.scripts.apply_sala_30nov`. Safe to repeat.

Does not group tickets onto one invoice. Does not retire the demo tails.
Loads the two real aircraft (YV2822 King Air 300 and YV3143 PA-31T), Paramillo
and Anaco, the manifest permission, and the INAC permit fields.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.fixtures.tvo_17nov import FLEET, MODELS, sheet_extra
from app.models.ticket import TicketTypeField
from app.repositories.catalog import CatalogItemRepository
from app.repositories.permission import PermissionRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.apply_passengers_permission import run_upgrade as grant_manifest
from app.scripts.init import SeedReport
from app.utils.audit_context import without_audit

logger = logging.getLogger(__name__)

AIRPORTS = (
    {"code": "SVAN", "name": "Anaco", "extra": "domestic", "sort_order": 6},
    {"code": "SVPM", "name": "Paramillo", "extra": "domestic", "sort_order": 7},
)

INAC_FIELDS: tuple[dict[str, Any], ...] = (
    {
        "key": "inac_permit",
        "label": "Permiso especial INAC",
        "type": "checkbox",
        "help": "Hace falta cuando la ruta pasa por un aeropuerto no controlado. Se pide al INAC con 24 horas.",
        "edit_permission": "operations.request",
        "sort_order": 41,
    },
    {
        "key": "inac_permit_number",
        "label": "Número del permiso INAC",
        "type": "text",
        "help": "El número del permiso especial.",
        "depends_on": "when:inac_permit",
        "edit_permission": "operations.request",
        "sort_order": 42,
    },
)


async def _upsert_catalog(
    repo: CatalogItemRepository, catalog: str, item: dict[str, Any], report: SeedReport
) -> None:
    payload = {
        "name": item["name"],
        "extra": item.get("extra"),
        "sort_order": item.get("sort_order", 0),
        "is_active": True,
    }
    current = await repo.get_by_catalog_code(catalog, item["code"])
    if current is None:
        await repo.create({"catalog": catalog, "code": item["code"], "is_system": False, **payload})
        report.add(catalog)
        return
    changed = (
        current.name != payload["name"]
        or current.extra != payload["extra"]
        or not current.is_active
    )
    if not changed:
        return
    current.name = payload["name"]
    current.extra = payload["extra"]
    current.is_active = True
    await repo.session.flush()
    report.add(catalog)


async def _inac_fields(session: AsyncSession, report: SeedReport) -> None:
    ticket_type = await TicketTypeRepository(session).get_by_code("operation")
    if ticket_type is None:
        return
    present = {field.key for field in ticket_type.fields}
    for spec in INAC_FIELDS:
        if spec["key"] in present:
            continue
        session.add(
            TicketTypeField(
                type_id=ticket_type.id,
                key=spec["key"],
                label=spec["label"],
                type=spec["type"],
                required=False,
                width="half",
                help=spec.get("help"),
                depends_on=spec.get("depends_on"),
                edit_permission=spec.get("edit_permission"),
                sort_order=spec["sort_order"],
            )
        )
        report.add("inac_fields")
    await session.flush()


async def run(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        manifest = await grant_manifest(session)
        for kind, count in manifest.created.items():
            report.created[kind] = report.created.get(kind, 0) + count
        repo = CatalogItemRepository(session)
        for model in MODELS:
            await _upsert_catalog(repo, "aircraft_models", model, report)
        for aircraft in FLEET:
            await _upsert_catalog(
                repo,
                "aircrafts",
                {
                    "code": aircraft["code"],
                    "name": aircraft["name"],
                    "extra": aircraft["extra"],
                    "sort_order": aircraft["sort_order"],
                },
                report,
            )
            await _upsert_catalog(
                repo,
                "aircraft_sheets",
                {
                    "code": aircraft["code"],
                    "name": aircraft["code"],
                    "extra": sheet_extra(aircraft),
                    "sort_order": aircraft["sort_order"],
                },
                report,
            )
        for airport in AIRPORTS:
            await _upsert_catalog(repo, "airports", airport, report)
        await _inac_fields(session, report)
        await PermissionRepository(session).sync_superuser_roles()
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
    print(f"sala 30 nov: {result.created or 'already applied'}")
