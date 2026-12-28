from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from fastapi_basekit.exceptions.api_exceptions import NotFoundException

from app.config.catalogs import CATALOG_DEFINITIONS, CATALOG_ITEM_CODE_MAX, CATALOG_KEYS
from app.utils.daily_rates import DAILY_RATES_CATALOG, normalize_daily_rate
from app.config.notifications import ROLE_COPILOT, ROLE_EXECUTIVE, ROLE_PILOT, NotificationKind
from app.utils.crew_link import bind_fixed_crew
from app.utils.model_link import resolve_aircraft_extra
from app.exceptions.admin import AdminError
from app.exceptions.tickets import TicketError
from app.utils.airport_control import CONTROLLED, UNCONTROLLED
from app.models.catalog import CatalogItem
from app.repositories.catalog import CatalogItemRepository
from app.services.base import ProjectService
from app.services.airworthiness import AIRCRAFT_MANAGE, BLOCKING_CONDITIONS, sheet_data
from app.services.bulk_import import BulkImportMixin
from app.services.notification_service import NotificationService
from app.utils.bulk_import import RowPlan
from app.utils.slug import slugify

SHEETS_CATALOG = "aircraft_sheets"
OPERATIONAL = "operational"

_CODE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def sheet_status(extra: str | None) -> str:
    """Status stored in an aircraft sheet."""
    return str(sheet_data(extra).get("status") or "").strip()


def returned_to_service(before: str | None, after: str | None) -> bool:
    """True when a sheet that already had a non-operational condition becomes operational.

    A blank sheet filled in as operational is a first load, not a return to service.
    """
    previous = sheet_status(before)
    if previous in ("", OPERATIONAL):
        return False
    return sheet_status(after) == OPERATIONAL


COMPLETE_PERMISSIONS = {
    "airports": "catalogs.airports.manage",
    "suppliers": "catalogs.suppliers.manage",
}


class CatalogService(BulkImportMixin, ProjectService[CatalogItem]):
    repository: CatalogItemRepository

    filter_whitelist = frozenset({"catalog", "is_active"})
    search_fields = ["name", "code"]

    def _airports_only(self) -> bool:
        principal = self.principal
        return (
            principal.role_code in {"pilot", "copilot"}
            and "catalogs.manage" not in principal.permissions
        )

    def _aircraft_only(self) -> bool:
        return (
            AIRCRAFT_MANAGE in self.principal.permissions
            and "catalogs.manage" not in self.principal.permissions
        )

    def _may_complete(self, catalog: str) -> bool:
        """Create and correct records of one catalog, without managing the others."""
        permission = COMPLETE_PERMISSIONS.get(catalog)
        return permission is not None and permission in self.principal.permissions

    def get_filters(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        applied = super().get_filters(filters)
        catalog = applied.get("catalog")
        if catalog is not None and catalog not in CATALOG_KEYS:
            raise AdminError("validation", "El catálogo indicado no existe.", field="catalog")
        active = applied.get("is_active")
        if self._airports_only():
            if catalog not in {None, "airports"}:
                # The form dropdowns request one explicit catalogue with active items only.
                if active is not True:
                    raise TicketError(
                        "forbidden", "La tripulación solo administra el catálogo de aeropuertos."
                    )
                return {"catalog": catalog, "is_active": True}
            allowed: dict[str, Any] = {"catalog": "airports"}
            if active is not None:
                allowed["is_active"] = active
            return allowed
        if self._aircraft_only():
            fleet_catalogs = {
                "aircrafts",
                "aircraft_brands",
                "aircraft_models",
                SHEETS_CATALOG,
                "aircraft_statuses",
            }
            if catalog is None:
                # The default list opens the fleet. Item reads and updates must
                # also reach the sheets that hold each aircraft's condition.
                return {
                    **applied,
                    "catalog": sorted(fleet_catalogs) if filters is None else "aircrafts",
                }
            if catalog not in fleet_catalogs:
                if active is not True:
                    raise TicketError(
                        "forbidden", "Mantenimiento solo administra el catálogo de aeronaves."
                    )
                return {"catalog": catalog, "is_active": True}
        if not {"catalogs.view", "catalogs.manage"} & self.principal.permissions:
            return {**applied, "is_active": True}
        return applied

    async def user_options(self, role_code: str) -> list[dict[str, str]]:
        return [
            {"value": n, "label": n} for n in await self.repository.active_user_names(role_code)
        ]

    async def definitions(self) -> list[dict[str, Any]]:
        counts = await self.repository.count_by_catalog()
        return [
            {
                "key": d.key,
                "name": d.name,
                "description": d.description,
                "items_count": counts.get(d.key, 0),
            }
            for d in CATALOG_DEFINITIONS
            if (not self._airports_only() or d.key == "airports")
            and (not self._aircraft_only() or d.key == "aircrafts")
        ]

    @staticmethod
    def _resolve_code(name: str, raw_code: str | None) -> str:
        code = (raw_code or "").strip() or slugify(name)
        if not code or not _CODE_PATTERN.match(code):
            raise AdminError(
                "validation",
                "El código solo admite letras, números, punto, guion y guion bajo.",
                field="code",
            )
        return code

    # ---- bulk import hooks (see BulkImportMixin) -----------------------------------

    async def import_prepare(self, rows, *, catalog: str) -> dict[str, Any]:
        if catalog not in CATALOG_KEYS:
            raise AdminError("validation", "El catálogo indicado no existe.", field="catalog")
        return {
            "catalog": catalog,
            "existing": await self.repository.items_by_code(catalog),
            "seen": set(),
            "next_order": await self.repository.next_sort_order(catalog),
        }

    async def import_plan_row(self, row, context) -> RowPlan:
        if context["catalog"] == DAILY_RATES_CATALOG:
            return self._plan_daily_rate(row, context)
        name = (row.name or "").strip()
        if not 2 <= len(name) <= 200:
            raise AdminError("validation", "El nombre debe tener entre 2 y 200 caracteres.", "name")
        code = self._resolve_code(name, row.code)
        if len(code) > CATALOG_ITEM_CODE_MAX:
            raise AdminError(
                "validation", f"El código admite hasta {CATALOG_ITEM_CODE_MAX} caracteres.", "code"
            )
        if code in context["seen"]:
            raise AdminError("duplicate", "El código se repite en el archivo.", field="code")
        context["seen"].add(code)
        extra = (row.extra or "").strip() or None
        if extra and len(extra) > 2000:
            raise AdminError("validation", "El detalle admite hasta 2000 caracteres.", "extra")
        current = context["existing"].get(code)
        if current is None:
            return RowPlan("create", {"code": code, "name": name, "extra": extra})
        if current.name == name and current.extra == extra:
            return RowPlan("skip")
        return RowPlan("update", {"name": name, "extra": extra}, target=current)

    async def import_apply_plan(self, plan: RowPlan, context) -> None:
        if plan.action == "update":
            if context["catalog"] in {"aircrafts", SHEETS_CATALOG}:
                await self.update(plan.target.id, plan.data)
                return
            await self.repository.update(plan.target.id, plan.data)
            return
        if context["catalog"] in {"aircrafts", SHEETS_CATALOG}:
            await self.create({**plan.data, "catalog": context["catalog"]})
            context["next_order"] += 1
            return
        order = plan.data.pop("sort_order", None)
        await self.repository.create(
            {
                **plan.data,
                "catalog": context["catalog"],
                "is_system": False,
                "is_active": True,
                "sort_order": context["next_order"] if order is None else order,
            }
        )
        context["next_order"] += 1

    def _plan_daily_rate(self, row, context) -> RowPlan:
        code, name, extra, order = normalize_daily_rate(row.code, row.extra)
        if code in context["seen"]:
            raise AdminError("duplicate", "La fecha se repite en el archivo.", field="code")
        context["seen"].add(code)
        current = context["existing"].get(code)
        if current is None:
            return RowPlan(
                "create", {"code": code, "name": name, "extra": extra, "sort_order": order}
            )
        if current.name == name and current.extra == extra:
            return RowPlan("skip")
        return RowPlan("update", {"name": name, "extra": extra}, target=current)

    async def create(self, payload, check_fields=None) -> CatalogItem:
        data = payload.model_dump() if hasattr(payload, "model_dump") else dict(payload)
        catalog = data["catalog"]
        if catalog in {"aircrafts", SHEETS_CATALOG}:
            await self.airworthiness.lock()
        if "catalogs.manage" not in self.principal.permissions and not self._may_complete(catalog):
            raise TicketError("forbidden", "No puedes agregar registros a este catálogo.")
        if catalog not in CATALOG_KEYS:
            raise AdminError("validation", "El catálogo indicado no existe.", field="catalog")
        order: int | None = None
        if catalog == DAILY_RATES_CATALOG:
            code, name, extra, order = normalize_daily_rate(data.get("code"), data.get("extra"))
        else:
            name = data["name"].strip()
            code = self._resolve_code(name, data.get("code"))
            extra = data.get("extra")
        if catalog == "aircraft_models":
            extra = await self._brand_code(extra)
        elif catalog == "aircrafts":
            extra = await self._model_code(extra, required=False)
        if await self.repository.get_by_catalog_code(catalog, code):
            raise AdminError(
                "duplicate",
                (
                    "Ya existe la tasa de ese día."
                    if catalog == DAILY_RATES_CATALOG
                    else "Ya existe un registro con ese código en este catálogo."
                ),
                field="code",
            )
        created = await self.repository.create(
            {
                "catalog": catalog,
                "code": code,
                "name": name,
                "extra": extra,
                "control": self._control(catalog, data.get("control")),
                "runway_length_m": self._runway_length(catalog, data.get("runway_length_m")),
                "is_system": False,
                "is_active": True,
                "sort_order": (
                    order if order is not None else await self.repository.next_sort_order(catalog)
                ),
            }
        )
        if catalog == SHEETS_CATALOG:
            await bind_fixed_crew(self.repository.session, created.code, created.extra)
        if catalog in {"aircrafts", SHEETS_CATALOG}:
            await self.airworthiness.sync_tail(created.code)
        return created

    async def save_daily_quotes(
        self, *, day: date, usd: float, eur: float
    ) -> tuple[CatalogItem, bool]:
        """Create the day's BCV pair, or replace the one already stored for that date."""
        code, name, extra, order = normalize_daily_rate(
            day.isoformat(), json.dumps({"usd": usd, "eur": eur})
        )
        current = await self.repository.get_by_catalog_code(DAILY_RATES_CATALOG, code)
        if current is None:
            created = await self.repository.create(
                {
                    "catalog": DAILY_RATES_CATALOG,
                    "code": code,
                    "name": name,
                    "extra": extra,
                    "is_system": False,
                    "is_active": True,
                    "sort_order": order,
                }
            )
            return created, True
        updated = await self.repository.update(
            current.id, {"name": name, "extra": extra, "is_active": True}
        )
        return updated, False

    async def update(self, id, data) -> CatalogItem:  # noqa: A002
        payload = data.model_dump(exclude_unset=True) if hasattr(data, "model_dump") else dict(data)
        await self.airworthiness.lock()
        item = await self.repository.get_scoped(id)
        if item is None:
            raise NotFoundException(f"id={id} no encontrado")
        if "catalogs.manage" not in self.principal.permissions:
            can_aircraft = AIRCRAFT_MANAGE in self.principal.permissions
            if can_aircraft and item.catalog == "aircrafts" and set(payload) == {"is_active"}:
                pass
            elif can_aircraft and item.catalog == SHEETS_CATALOG and set(payload) == {"extra"}:
                before_sheet, after_sheet = sheet_data(item.extra), sheet_data(payload.get("extra"))
                fields = {
                    key
                    for key in before_sheet.keys() | after_sheet.keys()
                    if before_sheet.get(key) != after_sheet.get(key)
                }
                if fields - {"status", "expected_return"} or not after_sheet.get("status"):
                    raise TicketError(
                        "forbidden", "Solo puedes modificar la condición de la aeronave."
                    )
            elif not self._may_complete(item.catalog) or (
                "is_active" in payload and payload["is_active"] != item.is_active
            ):
                raise TicketError("forbidden", "No puedes administrar este registro del catálogo.")
        if item.catalog == SHEETS_CATALOG and "extra" in payload:
            condition = sheet_status(payload.get("extra"))
            if condition and condition not in await self.repository.active_codes(
                "aircraft_statuses"
            ):
                raise AdminError(
                    "validation", "Selecciona una condición válida de aeronave.", field="extra"
                )
            if (
                condition not in BLOCKING_CONDITIONS
                and await self.airworthiness.repository.grounded_report(item.code)
            ):
                raise AdminError(
                    "validation",
                    "La aeronave tiene un reporte técnico detenido pendiente de resolver.",
                    field="extra",
                )
        if payload.get("is_active") is None:
            payload.pop("is_active", None)
        if payload.get("name") is None:
            payload.pop("name", None)
        elif "name" in payload:
            payload["name"] = payload["name"].strip()
        if payload.get("is_active") is False and item.is_system:
            raise AdminError("protected", "Ese registro es del sistema y no puede desactivarse.")
        raw_code = payload.pop("code", None)
        allowed = {
            k: v
            for k, v in payload.items()
            if k in ("name", "extra", "is_active", "control", "runway_length_m")
        }
        new_code = await self._accept_code(item, raw_code, allowed.get("name"))
        if new_code:
            allowed["code"] = new_code
        if "control" in allowed:
            allowed["control"] = self._control(item.catalog, allowed.get("control"))
        if "runway_length_m" in allowed:
            if item.catalog != "airports":
                allowed.pop("runway_length_m")
            else:
                allowed["runway_length_m"] = self._runway_length(
                    item.catalog, allowed.get("runway_length_m")
                )
        if item.catalog == DAILY_RATES_CATALOG and "extra" in allowed:
            _code, name, extra, _order = normalize_daily_rate(item.code, allowed.get("extra"))
            allowed["name"] = name
            allowed["extra"] = extra
        elif item.catalog == "aircrafts" and "extra" in allowed:
            allowed["extra"] = await self._model_code(
                resolve_aircraft_extra(item.extra, allowed.get("extra"), sent=True),
                required=False,
            )
        elif item.catalog == "aircraft_models" and "extra" in allowed:
            allowed["extra"] = await self._brand_code(allowed.get("extra"))
        before = item.extra
        old_code = item.code
        updated = await super().update(id, allowed)
        if new_code:
            await self.repository.rewrite_code(item.catalog, old_code, new_code, updated.name)
        if item.catalog == SHEETS_CATALOG and "extra" in allowed:
            await bind_fixed_crew(self.repository.session, updated.code, updated.extra)
            await self._aircraft_returned(updated.code, before, updated.extra)
        if item.catalog in {"aircrafts", SHEETS_CATALOG}:
            await self.airworthiness.sync_tail(updated.code)
        return updated

    async def _accept_code(
        self, item: CatalogItem, raw_code: str | None, name: str | None
    ) -> str | None:
        """A new code for this item, or None when the request leaves it as it is.

        The catalog key stays fixed. System rows and the daily rate (its code is the date)
        keep theirs. Airports and registrations are stored in uppercase, which is how the
        flight already writes them.
        """
        if not raw_code:
            return None
        resolved = self._resolve_code(name or item.name, raw_code)
        if item.catalog in {"airports", "aircrafts", SHEETS_CATALOG}:
            resolved = resolved.upper()
        if len(resolved) > CATALOG_ITEM_CODE_MAX:
            raise AdminError(
                "validation",
                f"El código admite hasta {CATALOG_ITEM_CODE_MAX} caracteres.",
                field="code",
            )
        if resolved == item.code:
            return None
        if item.is_system or item.catalog == DAILY_RATES_CATALOG:
            raise AdminError("protected", "Ese código no se puede cambiar.", field="code")
        clash = await self.repository.get_by_catalog_code(item.catalog, resolved)
        if clash is not None:
            raise AdminError(
                "duplicate",
                "Ya existe un registro con ese código en este catálogo.",
                field="code",
            )
        if item.catalog in {"aircrafts", SHEETS_CATALOG}:
            other = SHEETS_CATALOG if item.catalog == "aircrafts" else "aircrafts"
            other_row = await self.repository.get_by_catalog_code(other, resolved)
            own = await self.repository.get_by_catalog_code(other, item.code)
            if other_row is not None and (own is None or other_row.id != own.id):
                raise AdminError("duplicate", "Ya existe la ficha de esa matrícula.", field="code")
        return resolved

    async def _brand_code(self, extra: object) -> str:
        code = str(extra or "").strip()
        if not code:
            raise AdminError("validation", "El modelo tiene que indicar su marca.", field="extra")
        brand = await self.repository.get_by_catalog_code("aircraft_brands", code)
        if brand is None or not brand.is_active:
            raise AdminError("validation", "Esa marca no está en el catálogo.", field="extra")
        return code

    async def _model_code(self, extra: object, *, required: bool) -> str | None:
        code = str(extra or "").strip()
        if not code:
            if required:
                raise AdminError(
                    "validation", "La aeronave tiene que indicar su modelo.", field="extra"
                )
            return None
        model = await self.repository.get_by_catalog_code("aircraft_models", code)
        if model is None or not model.is_active:
            raise AdminError("validation", "Ese modelo no está en el catálogo.", field="extra")
        return code

    def _runway_length(self, catalog: str, value: object) -> int | None:
        """Metres of the longest runway. Only an airport stores it, and it may be empty."""
        if catalog != "airports" or value is None or value == "":
            return None
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 30000:
            raise AdminError(
                "validation",
                "La longitud de pista se indica en metros, entre 1 y 30000.",
                field="runway_length_m",
            )
        return value

    def _control(self, catalog: str, value: object) -> str | None:
        if catalog != "airports":
            return None
        if value is None or value == "":
            return None
        text = str(value).strip().lower()
        if text not in {CONTROLLED, UNCONTROLLED}:
            raise AdminError(
                "validation",
                "El control del aeropuerto es «controlado» o «no controlado».",
                field="control",
            )
        return text

    async def _aircraft_returned(self, tail: str, before: str | None, after: str | None) -> None:
        """Tell the flight crew and general management when a tail comes back to service.

        A first load, or a sheet that was already operational, does not notify.
        """
        if not returned_to_service(before, after) or await self.airworthiness.global_reason(tail):
            return
        notifications = getattr(self, "notifications", None)
        roles = getattr(self, "roles", None)
        if notifications is None or roles is None:
            return
        service = NotificationService(notifications, request=self.request, roles=roles)
        await service.notify(
            NotificationKind.AIRCRAFT_AVAILABLE,
            "Aeronave disponible",
            f"{tail} volvió a estar operativa.",
            roles=await service._roles([ROLE_EXECUTIVE, ROLE_PILOT, ROLE_COPILOT]),
        )

    async def delete(self, id) -> bool:  # noqa: A002
        await self.airworthiness.lock()
        item = await self.repository.get_scoped(id)
        if item is None:
            raise NotFoundException(f"id={id} no encontrado")
        if item.is_system:
            raise AdminError("protected", "Ese registro es del sistema y no puede eliminarse.")
        if await self.repository.is_in_use(item):
            raise AdminError(
                "in_use", "El registro está en uso. Desactívalo en lugar de eliminarlo."
            )
        return await super().delete(id)
