"""Invoice grouping, calendar, and the open combinations of a trip.

`python -m app.scripts.apply_invoice_calendar`. Safe to repeat.

Passenger encryption and politically exposed persons stay out of this phase.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.models.ticket import TicketTypeField
from app.repositories.permission import PermissionRepository
from app.repositories.role import RoleRepository
from app.scripts.init import SeedReport, _seed_modules, _seed_permissions
from app.utils.audit_context import without_audit
from app.utils.seed_loader import load_seeds

logger = logging.getLogger(__name__)

CONDITION_HELP = (
    "Ida y vuelta, solo dejar y solo buscar no van juntos. Ida y vuelta es el mismo cliente. "
    "La vuelta elige de qué aeropuerto sale, con otra fecha y hora, hacia otro aeropuerto. "
    "Pernocta pide desde cuándo y hasta cuándo queda el avión. Entre la llegada y ese inicio "
    "el avión puede hacer otro vuelo, salvo que el cliente exija exclusividad. Escala se puede sumar."
)
RETURN_HELP = "Fecha y hora de la vuelta. El aeropuerto se elige en Sale de."

GRANTS = {
    "operations": ("invoices.view", "calendar.view", "calendar.manage"),
    "admin": ("invoices.view", "invoices.manage", "calendar.view", "calendar.manage"),
    "executive": ("invoices.view", "calendar.view", "calendar.manage"),
    "pilot": ("calendar.view", "calendar.manage"),
    "copilot": ("calendar.view", "calendar.manage"),
    "maintenance": ("calendar.view", "calendar.manage"),
    "ground": ("calendar.view", "calendar.manage"),
    "avsec": ("calendar.view", "calendar.manage"),
}


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    seeds = load_seeds()
    with without_audit():
        await _seed_modules(session, seeds, report)
        await _seed_permissions(session, seeds, report)
        permissions = PermissionRepository(session)
        linked = await permissions.sync_superuser_roles()
        if linked:
            report.add("superuser_links", linked)
        roles = RoleRepository(session)
        for role_code, codes in GRANTS.items():
            role = await roles.get_by_code(role_code)
            if role is None:
                continue
            held = {item.code for item in role.permissions}
            extra = []
            for code in codes:
                if code in held:
                    continue
                permission = await permissions.get_by_code(code)
                if permission is None:
                    raise RuntimeError(f"Permission {code} was not created")
                extra.append(permission)
            if not extra:
                continue
            await roles.replace_permissions(role, [*role.permissions, *extra])
            report.add("role_grants")
        fields = (
            await session.execute(
                select(TicketTypeField).where(
                    TicketTypeField.key.in_(("service_condition", "return_date"))
                )
            )
        ).scalars()
        for field in fields:
            wanted = CONDITION_HELP if field.key == "service_condition" else RETURN_HELP
            if field.help == wanted:
                continue
            field.help = wanted
            report.add("field_help")
        await session.flush()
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
    print(f"invoice and calendar: {result.created or 'already applied'}")
