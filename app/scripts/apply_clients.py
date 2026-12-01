"""Idempotent upgrade of an EXISTING database: `python -m app.scripts.apply_clients`.

The seed never overwrites a role that already exists. This script:

1. creates the modules `clients` and `persons` and their permissions when missing;
2. grants view and manage of people to Operaciones, Gerencia General and Administración;
3. grants client creation only to Gerencia General (`executive`) and Administración (`admin`).

Operaciones can read clients so an operation can be linked to one. It does not create them.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.permission import PermissionRepository
from app.repositories.role import RoleRepository
from app.scripts.init import SeedReport, _seed_modules, _seed_permissions
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.seed_loader import load_seeds

logger = logging.getLogger(__name__)

GRANTS = {
    "operations": ("clients.view", "persons.view", "persons.manage"),
    "executive": ("clients.view", "clients.manage", "persons.view", "persons.manage"),
    "admin": ("clients.view", "clients.manage", "persons.view", "persons.manage"),
}


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    seeds = load_seeds()
    with without_audit():
        await _seed_modules(session, seeds, report)
        await _seed_permissions(session, seeds, report)
        permissions = PermissionRepository(session)
        roles = RoleRepository(session)
        for role_code, codes in GRANTS.items():
            role = await roles.get_by_code(role_code)
            if role is None:
                continue
            held = {p.code for p in role.permissions}
            missing = [code for code in codes if code not in held]
            if not missing:
                continue
            extra = []
            for code in missing:
                permission = await permissions.get_by_code(code)
                if permission is None:
                    raise RuntimeError(f"Permission {code} was not created")
                extra.append(permission)
            await roles.replace_permissions(role, [*role.permissions, *extra])
            report.add("role_grants")
        linked = await permissions.sync_superuser_roles()
        if linked:
            report.add("superuser_links", linked)
    if report.total:
        detail = ", ".join(f"{count} {kind}" for kind, count in sorted(report.created.items()))
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.ROLE,
                entity_id="clients-persons",
                entity_label="Clientes y personas",
                summary=f"Directorio de clientes y personas: {detail}",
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
    print(f"clients and persons: {result.created or 'already applied'}")
