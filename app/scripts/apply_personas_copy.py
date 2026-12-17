"""Rename visible copy from pasajeros to personas on a database that already exists.

`python -m app.scripts.apply_personas_copy`. Safe to repeat.

The seed does not overwrite a module, a catalog name, a form or a rule that
already exists. Codes, routes and permission codes stay.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from app.config import database
from app.models.access import Module
from app.models.catalog import CatalogItem
from app.models.ticket import BusinessRule, TicketTypeField
from app.scripts.init import SeedReport
from app.utils.audit_context import without_audit

logger = logging.getLogger(__name__)

# Longer phrases first. "pasajeros" is replaced before "pasajero".
PHRASES = (
    ("Pasajeros, carga y correo", "Personas, carga y correo"),
    ("Manifiesto de pasajeros", "Manifiesto de personas"),
    ("asientos de pasajeros", "asientos de personas"),
    ("Más de 19 pasajeros", "Más de 19 personas"),
    ("no van pasajeros", "no van personas"),
    ("no se combinan pasajeros", "no se combinan personas"),
    ("no se mezclan pasajeros", "no se mezclan personas"),
    ("Sin pasajeros registrados", "Sin personas registradas"),
    ("Agregar pasajero", "Agregar persona"),
    ("Pasajeros", "Personas"),
    ("pasajeros", "personas"),
    ("Pasajero", "Persona"),
    ("pasajero", "persona"),
)


def rewrite(value: str | None) -> str | None:
    if not value or "pasajer" not in value.lower():
        return value
    text = value
    for old, new in PHRASES:
        text = text.replace(old, new)
    return text


def _rewrite_options(options: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    if not options:
        return options
    changed = False
    nxt: list[dict[str, Any]] = []
    for item in options:
        if not isinstance(item, dict):
            nxt.append(item)
            continue
        label = item.get("label")
        new_label = rewrite(label) if isinstance(label, str) else label
        if new_label != label:
            changed = True
            nxt.append({**item, "label": new_label})
        else:
            nxt.append(item)
    return nxt if changed else options


async def run(session) -> SeedReport:
    report = SeedReport()
    with without_audit():
        modules = (await session.execute(select(Module))).scalars().all()
        for module in modules:
            name = rewrite(module.name)
            description = rewrite(module.description)
            if name != module.name or description != module.description:
                module.name = name
                module.description = description
                report.add("modules")
        items = (await session.execute(select(CatalogItem))).scalars().all()
        for item in items:
            name = rewrite(item.name)
            extra = rewrite(item.extra)
            if name != item.name or extra != item.extra:
                item.name = name
                item.extra = extra
                report.add("catalogs")
        fields = (await session.execute(select(TicketTypeField))).scalars().all()
        for field in fields:
            label = rewrite(field.label)
            help_text = rewrite(field.help)
            options = _rewrite_options(field.options)
            if label == field.label and help_text == field.help and options is field.options:
                continue
            field.label = label
            field.help = help_text
            if options is not field.options:
                field.options = options
                flag_modified(field, "options")
            report.add("fields")
        rules = (await session.execute(select(BusinessRule))).scalars().all()
        for rule in rules:
            name = rewrite(rule.name)
            message = rewrite(rule.message)
            if name != rule.name or message != rule.message:
                rule.name = name
                rule.message = message
                report.add("rules")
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
    print(f"personas copy: {result.created or 'already applied'}")
