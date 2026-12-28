"""Idempotent seed: `python -m app.scripts.init`.

Loads app/fixtures/seeds.json in contract order (modules, permissions, roles, users,
catalogs) and then runs the registered hooks. Existing rows are left alone, except
permission names and descriptions (they follow the seed) and the operational catalogs
(fleet, sheets, airports, FBO and fuel brokers): those are inserted or brought up to
the seed on every run, so a database created earlier still receives them.
What an administrator changed in the other catalogs survives. Two more things are
re-synchronised: the superuser role, which must always hold the whole permission catalog,
and `sees_full_ticket` when the seed names it. Roles created before that flag existed
kept the column default and still saw the whole flowchart.
"""

from __future__ import annotations

import asyncio
import logging
import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.access import SEED_ALL_PERMISSIONS, SUPERUSER_ROLE_CODE
from app.config.audit import AuditAction, AuditEntity
from app.config.auth import PASSWORD_MIN_LENGTH
from app.config.security import hash_password
from app.config.settings import get_settings
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.catalog import CatalogItemRepository
from app.repositories.module import ModuleRepository
from app.repositories.permission import PermissionRepository
from app.repositories.role import RoleRepository
from app.repositories.user import UserRepository
from app.scripts.seed_hooks import SEED_HOOKS
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.seed_loader import SeedData, load_seeds

logger = logging.getLogger(__name__)

DEMO_PASSWORD = "demo1234"
# These catalogs are the operation's master data. A database that already has the code
# receives master-data corrections, while operational fleet holds survive a restart.
# Brands and models stay as an administrator left them: the catalog screens edit those names.
REFRESHED_CATALOGS = frozenset(
    {
        "aircrafts",
        "aircraft_sheets",
        "airports",
        "fbos",
        "fuel_suppliers",
    }
)


def catalog_seed_values(catalog: str, current: Any, item: dict) -> dict:
    values = {
        "name": item["name"],
        "extra": item.get("extra"),
        "sort_order": item.get("sort_order", 0),
        "is_active": current.is_active if catalog in {"aircrafts", "aircraft_sheets"} else True,
    }
    if catalog == "aircraft_sheets":
        from app.services.airworthiness import sheet_data

        stored = sheet_data(current.extra)
        wanted = sheet_data(values["extra"])
        for field in ("status", "expected_return"):
            if field in stored:
                wanted[field] = stored[field]
        if wanted == stored:
            values["extra"] = current.extra
        elif wanted:
            values["extra"] = json.dumps(wanted, ensure_ascii=False)
    return values


def catalog_needs_refresh(catalog: str, current: Any, item: dict) -> bool:
    """True when the stored master data differs, excluding maintenance decisions."""
    return catalog in REFRESHED_CATALOGS and any(
        getattr(current, key) != value
        for key, value in catalog_seed_values(catalog, current, item).items()
    )


@dataclass
class SeedReport:
    created: dict[str, int] = field(default_factory=dict)

    def add(self, kind: str, count: int = 1) -> None:
        self.created[kind] = self.created.get(kind, 0) + count

    @property
    def total(self) -> int:
        return sum(self.created.values())


def seed_password() -> tuple[str, bool]:
    """(password, must_change). Demo credentials are never created in production."""
    settings = get_settings()
    if settings.SEED_USER_PASSWORD:
        if len(settings.SEED_USER_PASSWORD) < PASSWORD_MIN_LENGTH and settings.is_production:
            raise RuntimeError(
                f"SEED_USER_PASSWORD needs at least {PASSWORD_MIN_LENGTH} characters"
            )
        return settings.SEED_USER_PASSWORD, settings.is_production
    if settings.is_production:
        raise RuntimeError("Set SEED_USER_PASSWORD to seed users in production")
    return DEMO_PASSWORD, False


async def _seed_modules(session: AsyncSession, data: SeedData, report: SeedReport) -> None:
    repo = ModuleRepository(session)
    for item in data.modules:
        if await repo.get_by_code(item["code"]):
            continue
        await repo.create(
            {
                "code": item["code"],
                "name": item["name"],
                "description": item.get("description"),
                "route": item.get("route"),
                "icon": item.get("icon"),
                "menu_permission": item.get("menu_permission"),
                "show_in_menu": item.get("show_in_menu", False),
                "sort_order": item.get("sort_order", 0),
                "is_system": item.get("is_system", False),
                "is_active": item.get("is_active", True),
            }
        )
        report.add("modules")


async def _seed_permissions(session: AsyncSession, data: SeedData, report: SeedReport) -> None:
    modules = ModuleRepository(session)
    permissions = PermissionRepository(session)
    for item in data.permissions:
        existing = await permissions.get_by_code(item["code"])
        if existing is not None:
            # A renamed label must reach a database that already has the code.
            name = item["name"]
            description = item.get("description")
            if existing.name != name or existing.description != description:
                existing.name = name
                existing.description = description
                report.add("permissions_updated")
            continue
        module = await modules.get_by_code(item["module_code"])
        if module is None:
            raise RuntimeError(f"Permission {item['code']} points to unknown module")
        await permissions.create_seeded(
            item["code"],
            item["name"],
            module,
            item.get("description"),
            item.get("is_system", False),
        )
        report.add("permissions")
        if item["code"] == "catalogs.aircrafts.manage":
            roles = RoleRepository(session)
            maintenance = await roles.get_by_code("maintenance")
            if maintenance is not None:
                grants = await permissions.by_codes(["catalogs.view", item["code"]])
                await roles.replace_permissions(
                    maintenance, [*maintenance.permissions, *grants.values()]
                )


# Ground support belongs to that role. Crew roles seeded earlier still hold the grant.
CREW_WITHOUT_GROUND = frozenset({"pilot", "copilot"})
GROUND_PERMISSION = "operations.ground"


def seeded_ticket_view(current: bool, item: dict[str, object]) -> bool | None:
    """The seed value when this role's ticket view must change. None leaves the row."""
    if "sees_full_ticket" not in item:
        return None
    wanted = bool(item["sees_full_ticket"])
    if bool(current) == wanted:
        return None
    return wanted


async def _seed_roles(
    session: AsyncSession, data: SeedData, report: SeedReport, created: set[str]
) -> None:
    roles = RoleRepository(session)
    permissions = PermissionRepository(session)
    for item in data.roles:
        existing = await roles.get_by_code(item["code"])
        if existing is not None:
            wanted_view = seeded_ticket_view(existing.sees_full_ticket, item)
            if wanted_view is not None:
                existing.sees_full_ticket = wanted_view
                await session.flush()
                report.add("role_ticket_view")
            if item["code"] in CREW_WITHOUT_GROUND and any(
                permission.code == GROUND_PERMISSION for permission in existing.permissions
            ):
                await roles.replace_permissions(
                    existing,
                    [
                        permission
                        for permission in existing.permissions
                        if permission.code != GROUND_PERMISSION
                    ],
                )
                report.add("crew_ground_revoked")
            continue
        wanted = item["permissions"]
        if wanted == SEED_ALL_PERMISSIONS:
            granted = await permissions.all_permissions()
        else:
            found = await permissions.by_codes(wanted)
            missing = [c for c in wanted if c not in found]
            if missing:
                raise RuntimeError(f"Role {item['code']} lists unknown permissions: {missing}")
            granted = [found[c] for c in wanted]
        await roles.create_with_permissions(
            {
                "code": item["code"],
                "name": item["name"],
                "description": item.get("description"),
                "is_system": item.get("is_system", False),
                "is_active": True,
                "has_all_permissions": wanted == SEED_ALL_PERMISSIONS
                or item["code"] == SUPERUSER_ROLE_CODE,
                "sees_full_ticket": bool(item.get("sees_full_ticket", True)),
            },
            granted,
        )
        report.add("roles")
        created.add(item["code"])
    added = await permissions.sync_superuser_roles()
    if added:
        report.add("superuser_links", added)


async def _seed_role_type_grants(
    session: AsyncSession, data: SeedData, report: SeedReport, created: set[str]
) -> None:
    """Per-type permissions for the roles created in THIS run (after the types exist).

    A role that already existed is left alone, so what an administrator removed from it is
    not granted again on the next boot."""
    roles, permissions = RoleRepository(session), PermissionRepository(session)
    for role_code, wanted in data.role_type_grants.items():
        if role_code not in created:
            continue
        role = await roles.get_by_code(role_code)
        found = await permissions.by_codes(wanted)
        missing = [c for c in wanted if c not in found]
        if role is None or missing:
            raise RuntimeError(f"Role {role_code} lists unknown type permissions: {missing}")
        await roles.replace_permissions(role, [*role.permissions, *found.values()])
        report.add("role_type_grants", len(found))


async def _restrict_existing_role_permissions(
    session: AsyncSession, data: SeedData, report: SeedReport
) -> None:
    """Replace legacy broad grants with the corresponding operational grants."""
    roles, permissions = RoleRepository(session), PermissionRepository(session)
    for code in ("pilot", "copilot", "maintenance", "admin", "ground", "avsec"):
        role = await roles.get_by_code(code)
        if role is None:
            continue
        held = {permission.code: permission for permission in role.permissions}
        replaced = set()
        for base in ("tickets.view", "tickets.create", "tickets.edit", "tickets.status"):
            wanted = [
                grant for grant in data.role_type_grants[code] if grant.startswith(base + ".")
            ]
            if base not in held or not wanted:
                continue
            held.update(await permissions.by_codes(wanted))
            replaced.add(base)
        if code in {"maintenance", "ground", "avsec"}:
            replaced.update(
                name
                for name in held
                if name == "tickets.status" or name.startswith("tickets.status.")
            )
        if code == "avsec":
            replaced.update(
                name
                for name in held
                if name == "tickets.create" or name.startswith("tickets.create.")
            )
        if code in {"pilot", "copilot"}:
            replaced.update({"invoices.view", "clients.view", "analytics.view"} & held.keys())
        if code in {"admin", "avsec"}:
            replaced.update({"catalogs.view"} & held.keys())
        if replaced:
            await roles.replace_permissions(
                role, [permission for name, permission in held.items() if name not in replaced]
            )
            report.add("restricted_role_permissions")

    for code in ("admin", "executive"):
        role = await roles.get_by_code(code)
        if role is None:
            continue
        held = {permission.code for permission in role.permissions}
        if "analytics.view" in held and "reconciliation.view" not in held:
            grant = await permissions.get_by_code("reconciliation.view")
            await roles.replace_permissions(role, [*role.permissions, grant])
            report.add("financial_role_reads")
    review = await ModuleRepository(session).get_by_code("review")
    if review and review.menu_permission == "tickets.edit":
        # The previous permission was generic editing. Move the existing
        # default reviewer role to the new permission once.
        admin = await roles.get_by_code("admin")
        grant = await permissions.get_by_code("review.validate")
        if admin and grant and grant.code not in {p.code for p in admin.permissions}:
            await roles.replace_permissions(admin, [*admin.permissions, grant])
            report.add("receipt_review_role")
        review.menu_permission = "review.validate"
        report.add("receipt_review_menu")

    module = await ModuleRepository(session).get_by_code("reconciliation")
    if module and module.menu_permission == "analytics.view":
        module.menu_permission = "reconciliation.view"
        report.add("financial_menu_permission")


async def _seed_users(session: AsyncSession, data: SeedData, report: SeedReport) -> None:
    users = UserRepository(session)
    roles = RoleRepository(session)
    pending = [u for u in data.users if not await users.get_by_email(u["email"])]
    if not pending:
        return
    password, must_change = seed_password()
    for item in pending:
        role = await roles.get_by_code(item["role_code"])
        if role is None:
            raise RuntimeError(f"User {item['email']} points to unknown role {item['role_code']}")
        await users.create(
            {
                "email": item["email"].lower(),
                "full_name": item["full_name"],
                "role_id": role.id,
                "location": item.get("location"),
                "aircraft_id": item.get("aircraft_code"),
                "avatar_url": item.get("avatar_url"),
                "password_hash": hash_password(password),
                "must_change_password": must_change,
                "is_active": True,
            }
        )
        report.add("users")


async def _seed_catalogs(session: AsyncSession, data: SeedData, report: SeedReport) -> None:
    catalogs = CatalogItemRepository(session)
    for key, items in data.catalogs.items():
        for item in items:
            current = await catalogs.get_by_catalog_code(key, item["code"])
            if current is None:
                await catalogs.create(
                    {
                        "catalog": key,
                        "code": item["code"],
                        "name": item["name"],
                        "extra": item.get("extra"),
                        "runway_length_m": item.get("runway_length_m"),
                        "is_system": item.get("is_system", False),
                        "is_active": True,
                        "sort_order": item.get("sort_order", 0),
                    }
                )
                report.add("catalog_items")
                continue
            if not catalog_needs_refresh(key, current, item):
                continue
            await catalogs.update(current.id, catalog_seed_values(key, current, item))
            report.add("catalog_items_updated")


async def run_seed(session: AsyncSession) -> SeedReport:
    data = load_seeds()
    report = SeedReport()
    with without_audit():
        await _seed_modules(session, data, report)
        await _seed_permissions(session, data, report)
        created_roles: set[str] = set()
        await _seed_roles(session, data, report, created_roles)
        await _seed_users(session, data, report)
        from app.repositories.airworthiness import AirworthinessRepository

        await AirworthinessRepository(session).lock()
        await _seed_catalogs(session, data, report)
        for hook in SEED_HOOKS:
            created = await hook(session)
            if created:
                report.add(hook.__name__, created)
        await _seed_role_type_grants(session, data, report, created_roles)
        await _restrict_existing_role_permissions(session, data, report)
    if report.total:
        # One summary event instead of one per seeded row.
        detail = ", ".join(f"{count} {kind}" for kind, count in sorted(report.created.items()))
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.CREATE,
                entity=AuditEntity.CATALOG,
                entity_id="seed",
                entity_label="Carga inicial",
                summary=f"Carga inicial de datos: {detail}",
                actor=SYSTEM_ACTOR,
            )
        )
    return report


async def main() -> SeedReport:
    async with database.AsyncSessionFactory() as session:
        report = await run_seed(session)
        await session.commit()
    await database.close_db()
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = asyncio.run(main())
    print(f"seed done: {result.created or 'nothing to create'}")
