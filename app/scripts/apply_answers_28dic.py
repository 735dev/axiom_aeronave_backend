"""Client answers of 28 Dec 2026 on an EXISTING database; safe to repeat:
`python -m app.scripts.apply_answers_28dic`.

1. Administration adds and corrects suppliers (`catalogs.suppliers.manage`).
2. Maintenance registers hangar incidents (`tickets.create.hangar_incident`).
3. The help of "Tipo de servicio" says people and cargo may share a RAV 91 flight. Only the
   seeded text is replaced: a help edited in the builder is kept.
"""

from __future__ import annotations

import asyncio

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.permission import PermissionRepository
from app.repositories.role import RoleRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.init import SeedReport, _seed_permissions
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.seed_loader import load_seeds

GRANTS = {
    "admin": "catalogs.suppliers.manage",
    "maintenance": "tickets.create.hangar_incident",
}
OLD_HELP = "Personas no va con carga ni con carga y correo."
NEW_HELP = (
    "En RAV 91 pueden ir personas y carga juntas, salvo mercancía peligrosa; "
    "en RAV 135 van en vuelos separados."
)


async def run(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _seed_permissions(session, load_seeds(), report)
        permissions = PermissionRepository(session)
        roles = RoleRepository(session)
        for role_code, code in GRANTS.items():
            permission = await permissions.get_by_code(code)
            if permission is None:
                raise RuntimeError(f"Permission {code} does not exist")
            role = await roles.get_by_code(role_code)
            if role is None or any(p.code == code for p in role.permissions):
                continue
            await roles.replace_permissions(role, [*role.permissions, permission])
            report.add("role_grants")
        operation = await TicketTypeRepository(session).get_by_code("operation")
        for field in operation.fields if operation else []:
            if field.key == "service_type" and OLD_HELP in (field.help or ""):
                field.help = field.help.replace(OLD_HELP, NEW_HELP)
                report.add("help")
        await session.flush()
    if report.total:
        detail = ", ".join(f"{count} {kind}" for kind, count in sorted(report.created.items()))
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.ROLE,
                entity_id="answers-28dic",
                entity_label="Permisos de Administración y Mantenimiento",
                summary=f"Proveedores, novedades en hangar y carga en RAV 91: {detail}",
                actor=SYSTEM_ACTOR,
            )
        )
    return report


async def main() -> SeedReport:
    async with database.AsyncSessionFactory() as session:
        report = await run(session)
        await session.commit()
    await database.close_db()
    return report


if __name__ == "__main__":
    result = asyncio.run(main())
    print(f"answers 28 Dec: {result.created or 'already applied'}")
