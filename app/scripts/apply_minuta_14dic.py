"""Rules from the 14 Dec 2026 meeting, on a database that already exists.

`python -m app.scripts.apply_minuta_14dic`. Safe to repeat.

- Tipo de operación leaves the form. Tipo de servicio accepts several values.
- Pernocta asks for a start and an end, plus exclusivity.
- Operaciones can note fuel and catering away from the base.
- Service names match the meeting. A stored single value becomes a list.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from app.config import database
from app.models.catalog import CatalogItem
from app.models.ticket import Ticket, TicketTypeField
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.init import SeedReport
from app.utils.audit_context import without_audit

logger = logging.getLogger(__name__)

KEEP = frozenset(
    {
        "service_type",
        "service_condition",
        "overnight_from",
        "overnight_from_time",
        "overnight_until",
        "overnight_until_time",
        "exclusive_hold",
        "off_base",
        "off_base_fuel_liters",
        "off_base_fuel_slip",
        "off_base_catering",
        "tow_lines",
    }
)
DROP = frozenset({"kind", "overnight_date"})
NAMES = {
    "cargo_mail": "Carga y correo",
    "on_demand": "Servicios especiales (INAC)",
    "live_animals": "Animales vivos",
}


def _seed_fields() -> dict[str, dict[str, Any]]:
    raw = json.loads(
        Path(__file__).resolve().parents[1].joinpath("fixtures/seeds.json").read_text()
    )
    operation = next(item for item in raw["ticket_types"] if item["code"] == "operation")
    return {field["key"]: field for field in operation["fields"] if field["key"] in KEEP}


def _copy(current: TicketTypeField, spec: dict[str, Any]) -> bool:
    changed = False
    for column in ("label", "type", "help", "width", "catalog", "depends_on", "edit_permission"):
        value = spec.get(column)
        if getattr(current, column) != value:
            setattr(current, column, value)
            changed = True
    options = spec.get("options")
    if current.options != options:
        current.options = options
        changed = True
    return changed


async def run(session) -> SeedReport:
    report = SeedReport()
    specs = _seed_fields()
    with without_audit():
        ticket_type = await TicketTypeRepository(session).get_by_code("operation")
        if ticket_type is None:
            return report
        present = {field.key: field for field in ticket_type.fields}
        for key in DROP:
            row = present.get(key)
            if row is None:
                continue
            await session.delete(row)
            report.add("drop_kind")
        for key, spec in specs.items():
            current = present.get(key)
            if current is None:
                session.add(
                    TicketTypeField(
                        type_id=ticket_type.id,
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
                report.add("minuta_fields")
                continue
            if _copy(current, spec):
                report.add("minuta_fields")
        items = (
            (
                await session.execute(
                    select(CatalogItem).where(CatalogItem.catalog == "service_types")
                )
            )
            .scalars()
            .all()
        )
        by_code = {item.code: item for item in items}
        order = {"cargo_mail": 4, "live_animals": 8}
        for code, name in NAMES.items():
            current = by_code.get(code)
            if current is None:
                session.add(
                    CatalogItem(
                        catalog="service_types",
                        code=code,
                        name=name,
                        is_system=True,
                        is_active=True,
                        sort_order=order.get(code, 0),
                    )
                )
                report.add("service_names")
            elif current.name != name:
                current.name = name
                report.add("service_names")
        tickets = (
            (await session.execute(select(Ticket).where(Ticket.type_id == ticket_type.id)))
            .scalars()
            .all()
        )
        for ticket in tickets:
            payload = dict(ticket.payload or {})
            raw = payload.get("service_type")
            if isinstance(raw, str) and raw.strip():
                payload["service_type"] = (
                    ["passengers", "cargo", "mail"] if raw.strip() == "combined" else [raw.strip()]
                )
                ticket.payload = payload
                flag_modified(ticket, "payload")
                report.add("service_values")
        await session.flush()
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
    print(f"minuta 14 dic: {result.created or 'already applied'}")
