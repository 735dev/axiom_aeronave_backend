"""Split manual status from editing, on a database that already exists.

`python -m app.scripts.apply_ticket_status`

The seed does not rewrite the permissions of a role that already exists. This script
is safe to repeat and only adds a missing grant:

1. refreshes permission names from the seed and creates `tickets.status` when missing;
2. creates `tickets.status.<type>` for every ticket type and links the superuser;
3. grants `tickets.status` to a role that already holds `tickets.edit` or `tickets.correct`;
4. grants `tickets.status.<type>` when the role holds only that type's edit or correct.

A role that ships with the seed only receives what the seed gives it.

Removing the checkbox later stays removed until this script runs again.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.models.access import Role
from app.models.ticket import TicketType
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.permission import PermissionRepository
from app.repositories.role import RoleRepository
from app.scripts.init import SEED_ALL_PERMISSIONS, SeedReport, _seed_permissions
from app.services.permission_service import PermissionService
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.seed_loader import SeedData, load_seeds

logger = logging.getLogger(__name__)

EDIT = "tickets.edit"
CORRECT = "tickets.correct"
STATUS = "tickets.status"


def status_codes_for(held: set[str]) -> set[str]:
    """The status grants that keep today's editors able to move the status."""
    wanted: set[str] = set()
    if EDIT in held or CORRECT in held:
        wanted.add(STATUS)
    for base in (EDIT, CORRECT):
        prefix = f"{base}."
        for code in held:
            if code.startswith(prefix):
                wanted.add(f"{STATUS}.{code[len(prefix):]}")
    return wanted


def beyond_seed(role_code: str, codes: set[str], seeds: SeedData) -> set[str]:
    """The codes the seed does not give to that role. Empty for a role of the client's own."""
    shipped = next((role for role in seeds.roles if role["code"] == role_code), None)
    if shipped is None or shipped["permissions"] == SEED_ALL_PERMISSIONS:
        return set()
    return codes - {*shipped["permissions"], *seeds.role_type_grants.get(role_code, [])}


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    seeds = load_seeds()
    with without_audit():
        await _seed_permissions(session, seeds, report)
        permissions = PermissionRepository(session)
        service = PermissionService(permissions, request=None)
        types = (await session.execute(select(TicketType.code, TicketType.name))).all()
        for code, name in types:
            await service.register_type_permissions(code, name)
        roles = (await session.execute(select(Role))).scalars().unique().all()
        role_repo = RoleRepository(session)
        for role in roles:
            held = {item.code for item in role.permissions}
            wanted = status_codes_for(held) - held
            missing = sorted(wanted - beyond_seed(role.code, wanted, seeds))
            if not missing:
                continue
            found = await permissions.by_codes(missing)
            grant = [found[code] for code in missing if code in found]
            if not grant:
                continue
            await role_repo.replace_permissions(role, [*role.permissions, *grant])
            report.add("role_grants", len(grant))
        added = await permissions.sync_superuser_roles()
        if added:
            report.add("superuser_links", added)
    if report.total:
        detail = ", ".join(f"{count} {kind}" for kind, count in sorted(report.created.items()))
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.ROLE,
                entity_id="ticket-status",
                entity_label="Cambiar el estado",
                summary=f"Permiso para cambiar el estado aparte de editar: {detail}",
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
    print(f"ticket status: {result.created or 'already applied'}")
