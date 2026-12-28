from __future__ import annotations

from importlib import import_module
from typing import Any

from sqlalchemy import String, cast, func, or_, select, update
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.sql import Select

from app.config.audit import AuditEntity
from app.config.catalogs import CATALOG_USAGE, is_user_source, user_source_role
from app.models.access import AppUser, Role
from app.models.catalog import CatalogItem
from app.models.calendar_event import CalendarEvent
from app.models.ticket import Ticket
from app.repositories.base import AuditedRepository

_AIRPORT_KEYS = ("origin", "destination", "alternate")
_SHEETS = "aircraft_sheets"


def _same(left: str, right: str) -> bool:
    return left.strip().upper() == right.strip().upper()


def _like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _rewrite_stops(value: object, old: str, new: str) -> tuple[object, bool]:
    if isinstance(value, str):
        changed = False
        lines: list[str] = []
        for line in value.splitlines():
            parts = line.split()
            if parts and _same(parts[0], old):
                parts[0] = new
                lines.append(" ".join(parts))
                changed = True
            else:
                lines.append(line)
        if not changed:
            return value, False
        ending = "\n" if value.endswith("\n") else ""
        return "\n".join(lines) + ending, True
    if isinstance(value, list):
        changed = False
        out: list[object] = []
        for entry in value:
            if isinstance(entry, dict) and _same(str(entry.get("airport") or ""), old):
                out.append({**entry, "airport": new})
                changed = True
            elif isinstance(entry, str) and _same(entry, old):
                out.append(new)
                changed = True
            else:
                out.append(entry)
        return out, changed
    return value, False


def _rewrite_relations(
    relations: object, kind: str, old: str, new: str, label: str
) -> tuple[list, bool]:
    if not isinstance(relations, list):
        return [], False
    changed = False
    out: list = []
    for rel in relations:
        if (
            isinstance(rel, dict)
            and rel.get("kind") == kind
            and _same(str(rel.get("code") or ""), old)
        ):
            out.append({**rel, "code": new, "label": label or rel.get("label")})
            changed = True
        else:
            out.append(rel)
    return out, changed


def _resolve_column(model_path: str, column: str):
    module_name, _, class_name = model_path.rpartition(".")
    return getattr(getattr(import_module(module_name), class_name), column)


class CatalogItemRepository(AuditedRepository[CatalogItem]):
    model = CatalogItem
    audit_entity = AuditEntity.CATALOG
    audit_labels = {
        "catalog": "Catálogo",
        "code": "Código",
        "name": "Nombre",
        "extra": "Detalle",
        "is_active": "Activo",
    }

    def build_list_queryset(self, **kwargs: Any) -> Select:
        return select(CatalogItem).order_by(
            CatalogItem.catalog, CatalogItem.sort_order, CatalogItem.code
        )

    def audit_label(self, obj: CatalogItem) -> str:
        return f"{obj.name} ({obj.catalog}:{obj.code})"

    async def get_by_catalog_code(self, catalog: str, code: str) -> CatalogItem | None:
        query = select(CatalogItem).where(CatalogItem.catalog == catalog, CatalogItem.code == code)
        return (await self.session.execute(query)).scalars().first()

    async def items_by_code(self, catalog: str) -> dict[str, CatalogItem]:
        query = select(CatalogItem).where(CatalogItem.catalog == catalog)
        return {i.code: i for i in (await self.session.execute(query)).scalars().all()}

    async def active_code_exists(self, catalog: str, code: str) -> bool:
        query = (
            select(CatalogItem.id)
            .where(
                CatalogItem.catalog == catalog,
                CatalogItem.code == code,
                CatalogItem.is_active.is_(True),
            )
            .limit(1)
        )
        return (await self.session.execute(query)).first() is not None

    async def active_user_names(self, role_code: str) -> list[str]:
        """Full names of the active users of a role, in alphabetical order."""
        query = (
            select(AppUser.full_name)
            .join(Role, Role.id == AppUser.role_id)
            .where(Role.code == role_code, AppUser.is_active.is_(True))
            .order_by(AppUser.full_name)
        )
        return list((await self.session.execute(query)).scalars().all())

    async def active_codes(self, catalog: str) -> set[str]:
        if is_user_source(catalog):
            return set(await self.active_user_names(user_source_role(catalog)))
        query = select(CatalogItem.code).where(
            CatalogItem.catalog == catalog, CatalogItem.is_active.is_(True)
        )
        return set((await self.session.execute(query)).scalars().all())

    async def active_names(self, catalog: str) -> dict[str, str]:
        """Active items as `code -> name`."""
        query = select(CatalogItem.code, CatalogItem.name).where(
            CatalogItem.catalog == catalog, CatalogItem.is_active.is_(True)
        )
        return {code: name for code, name in (await self.session.execute(query)).all()}

    async def active_extras(self, catalog: str) -> dict[str, str | None]:
        """Active items as `code -> extra` (the link to the parent catalog, when it has one)."""
        query = select(CatalogItem.code, CatalogItem.extra).where(
            CatalogItem.catalog == catalog, CatalogItem.is_active.is_(True)
        )
        return {code: extra for code, extra in (await self.session.execute(query)).all()}

    async def active_controls(self, catalog: str) -> dict[str, str | None]:
        query = select(CatalogItem.code, CatalogItem.control).where(
            CatalogItem.catalog == catalog, CatalogItem.is_active.is_(True)
        )
        return {code: control for code, control in (await self.session.execute(query)).all()}

    async def name_of(self, catalog: str, code: str) -> str | None:
        query = select(CatalogItem.name).where(
            CatalogItem.catalog == catalog, CatalogItem.code == code
        )
        return (await self.session.execute(query)).scalars().first()

    async def next_sort_order(self, catalog: str) -> int:
        query = select(func.coalesce(func.max(CatalogItem.sort_order), 0)).where(
            CatalogItem.catalog == catalog
        )
        return int((await self.session.execute(query)).scalar_one()) + 1

    async def count_by_catalog(self) -> dict[str, int]:
        query = select(CatalogItem.catalog, func.count(CatalogItem.id)).group_by(
            CatalogItem.catalog
        )
        return {key: int(total) for key, total in (await self.session.execute(query)).all()}

    async def rewrite_code(self, catalog: str, old: str, new: str, label: str) -> None:
        """Point stored references at a catalog code that just changed."""
        if not old or old == new:
            return
        if catalog == _SHEETS:
            twin = await self.get_by_catalog_code("aircrafts", old)
            if twin is not None and twin.code != new:
                await self.update(twin.id, {"code": new})
            await self._rewrite_aircraft_uses(old, new, label)
            return
        if catalog == "aircrafts":
            sheet = await self.get_by_catalog_code(_SHEETS, old)
            if sheet is not None and sheet.code != new:
                await self.update(sheet.id, {"code": new})
            await self._rewrite_aircraft_uses(old, new, label)
            return
        if catalog == "airports":
            await self._rewrite_airport_uses(old, new, label)
            return
        if catalog == "aircraft_models":
            await self._rewrite_extra("aircrafts", old, new)
            return
        if catalog == "aircraft_brands":
            await self._rewrite_extra("aircraft_models", old, new)
            return
        if catalog == "locations":
            await self.session.execute(
                update(AppUser)
                .where(func.upper(AppUser.location) == old.upper())
                .values(location=new)
            )

    async def _rewrite_extra(self, catalog: str, old: str, new: str) -> None:
        await self.session.execute(
            update(CatalogItem)
            .where(CatalogItem.catalog == catalog, func.upper(CatalogItem.extra) == old.upper())
            .values(extra=new)
        )

    async def _rewrite_aircraft_uses(self, old: str, new: str, label: str) -> None:
        await self.session.execute(
            update(CalendarEvent)
            .where(func.upper(CalendarEvent.aircraft_code) == old.upper())
            .values(aircraft_code=new)
        )
        await self.session.execute(
            update(AppUser)
            .where(func.upper(AppUser.aircraft_id) == old.upper())
            .values(aircraft_id=new)
        )
        for ticket in await self._tickets_mentioning(old):
            changed = False
            if ticket.aircraft_code and _same(ticket.aircraft_code, old):
                ticket.aircraft_code = new
                changed = True
            payload = dict(ticket.payload or {})
            if isinstance(payload.get("aircraft"), str) and _same(payload["aircraft"], old):
                payload["aircraft"] = new
                ticket.payload = payload
                flag_modified(ticket, "payload")
                changed = True
            relations, moved = _rewrite_relations(ticket.relations, "aircraft", old, new, label)
            if moved:
                ticket.relations = relations
                flag_modified(ticket, "relations")
                changed = True
            if changed:
                await self.session.flush()

    async def _rewrite_airport_uses(self, old: str, new: str, label: str) -> None:
        for ticket in await self._tickets_mentioning(old):
            payload = dict(ticket.payload or {})
            changed = False
            for key in _AIRPORT_KEYS:
                value = payload.get(key)
                if isinstance(value, str) and _same(value, old):
                    payload[key] = new
                    changed = True
            stops, stops_changed = _rewrite_stops(payload.get("stops"), old, new)
            if stops_changed:
                payload["stops"] = stops
                changed = True
            if changed:
                ticket.payload = payload
                flag_modified(ticket, "payload")
            relations, moved = _rewrite_relations(ticket.relations, "airport", old, new, label)
            if moved:
                ticket.relations = relations
                flag_modified(ticket, "relations")
            if changed or moved:
                await self.session.flush()

    async def _tickets_mentioning(self, code: str) -> list[Ticket]:
        escaped = _like(code)
        query = select(Ticket).where(
            or_(
                Ticket.aircraft_code.ilike(escaped, escape="\\"),
                cast(Ticket.payload, String).ilike(f"%{escaped}%", escape="\\"),
                cast(Ticket.relations, String).ilike(f"%{escaped}%", escape="\\"),
            )
        )
        return list((await self.session.execute(query)).scalars().all())

    async def is_in_use(self, item: CatalogItem) -> bool:
        """True when another table still stores this item's code."""
        for model_path, column_name in CATALOG_USAGE.get(item.catalog, ()):
            column = _resolve_column(model_path, column_name)
            query = select(column).where(column == item.code).limit(1)
            if (await self.session.execute(query)).first() is not None:
                return True
        return False
