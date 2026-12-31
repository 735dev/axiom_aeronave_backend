"""Tickets: creation, edition, status moves, decisions, authorization and readings.

Everything that decides lives here (validation against the type, money, numbering, rules,
closing requirements). Persistence is the repository's; the controller only adapts HTTP.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from collections.abc import Mapping
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi_basekit.exceptions.api_exceptions import NotFoundException
from sqlalchemy.orm.attributes import flag_modified

from app.config.settings import get_settings
from app.integrations.exchange_rate import ExchangeRateUnavailable, get_exchange_rate
from app.config.closing import ARRIVAL_KEY
from app.config.tickets import (
    AUTO_REPORT_PAYLOAD,
    AUTO_REPORT_ROLE_CODE,
    AUTO_REPORT_TITLE,
    AUTO_REPORT_TYPE_CODE,
    AIRCRAFTS_CATALOG,
    AIRPORTS_CATALOG,
    CONTROL_NUMBER_FIELD,
    CREW_ROUTE_KEYS,
    CURRENCY_CATALOG,
    EXCHANGE_RATE_KEY,
    PERM_DECIDE_ANY,
    PERM_EDIT,
    PERM_OPERATION_REQUEST,
    PERM_OPERATION_RESCHEDULE,
    PERM_OPERATION_SEAL,
    OPERATION_EXPIRED,
    OPERATION_PLANNED,
    EXPENSE_TYPE_CODE,
    OPERATION_TYPE_CODE,
    DecisionValue,
    ROUTE_DESTINATION_KEY,
    ROUTE_ORIGIN_KEY,
    ExtractionSource,
    ExtractionStatus,
    FieldRole,
    RelationKind,
    RuleAction,
    UNLISTED,
)
from app.exceptions.tickets import TicketError
from app.services.signature_store import STORAGE_DOWN, SignatureArchiveError, read_for_seal
from app.integrations.receipt_reader import ReadHints
from app.models.access import AppUser
from app.models.calendar_event import CalendarEvent, CalendarEventAssignee
from app.models.ticket import Ticket, TicketExtraction, TicketType, TicketTypeStatus
from app.repositories.calendar_event import CalendarEventRepository
from app.repositories.business_rule import BusinessRuleRepository
from app.repositories.catalog import CatalogItemRepository
from app.repositories.audit_trail import AuditEventRepository
from app.repositories.closing import TicketClosingRepository
from app.repositories.reconciliation import ReconciliationPeriodRepository
from app.repositories.role import RoleRepository
from app.repositories.ticket_support import TicketSupportRepository
from app.repositories.ticket import TicketRepository
from app.repositories.ticket_extraction import TicketExtractionRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.repositories.user import UserRepository
from app.services.base import ProjectService
from app.services.airworthiness import (
    FLIGHT_BLOCKED,
    airworthiness_observation,
    awaiting_departure,
    report_release_confirmed,
    report_requires_airworthiness,
)
from app.services.period_lock import PeriodLockMixin
from app.services.ticket_hooks import CLOSE_CHECKS, TICKET_HOOKS, TicketContext, TicketEvent
from app.utils import numbering
from app.utils.aircraft_coherence import AircraftKeys, aircraft_coherence_errors
from app.utils.aircraft_link import align_aircraft_link, copy_regime
from app.utils.parent_facts import inherit_parent_facts
from app.utils.crew_link import (
    FLIGHT_CREW,
    ROLE_COPILOT,
    ROLE_PILOT,
    fill_sheet_people,
    foreign_fields,
    shares_operational_step,
)
from app.utils.effective_permissions import effective_codes
from app.utils.daily_rates import DAILY_RATES_CATALOG, quotes_from_extra
from app.utils.expense_forecast import ExpenseForecast, build_forecast, route_legs
from app.utils.fixed_expenses import concepts_to_register, fixed_price
from app.utils.money import Money, eur_per_usd, resolve_money, to_decimal
from app.utils.headcount import stamp_headcount
from app.utils.passenger_mode import MODE_PEOPLE, flight_day, write_people_counts
from app.utils.capacity import seat_limit, seat_message
from app.config.runway import blocked_airport, runway_message
from app.utils.operation_rules import (
    PAST_DATE,
    ANIMAL_PERMIT_FIELD,
    INAC_ATTACHMENT_FIELD,
    INAC_CHILD_FIELD,
    INAC_CHILD_TYPE,
    apply_uncontrolled_hit,
    caracas_today,
    document_problem,
    operation_points,
    past_operation_date,
    regime_service_problem,
    return_airport_problem,
    route_is_uncontrolled,
)
from app.utils.operation_scope import scope_for
from app.repositories.passenger import TicketPassengerRepository
from app.utils.person_identity import person_document_key
from app.utils.reservation import (
    aircraft_spans,
    occupation,
    occupied_message,
    overlaps,
    passenger_busy_message,
)
from app.utils.service_rules import service_problem
from app.utils.route_order import (
    parse_stops,
    flight_bounds,
    flight_notes,
    flight_title,
    route_order_problem,
)
from app.utils.closing import (
    expense_requires_receipt,
    blockers as closing_blockers,
    hard_block_message,
)
from app.config.closing import BlockerKind
from app.config.attachments import OPERATION_RECEIPT_CONCEPTS, can_view_attachment
from app.utils.actt import arrival_confirmed, route_confirmation, stamp_actt
from app.utils.preflight import (
    base_fuel_pending,
    clearance_granted,
    findings_summary,
    preflight_problem,
    preflight_required,
)
from app.utils.off_base_fuel import FIELD as OFF_BASE_FUEL_ENTRIES, fuel_receipt_total
from app.utils.quick_log import flight_time_problem
from app.utils.report_progress import status_for_rules
from app.utils.review_gate import corrections as reading_corrections
from app.utils.review_gate import unreviewed_fields
from app.utils.supplier_match import match_supplier
from app.utils.rules_engine import (
    Facts,
    RuleLike,
    evaluate,
    merge_hits,
    missing_authorization,
    route_of,
)
from app.schemas.audit import AuditEventRead
from app.utils.principal import Principal
from app.utils.ticket_access import (
    can_correct,
    can_create,
    can_edit,
    can_status,
    can_view,
    only_own_expenses,
)
from app.utils.ticket_payload import (
    STEP_GRANT_PREFIX,
    PayloadResult,
    catalogs_needed,
    missing_labels,
    option_values,
    validate_payload,
    visible_payload,
)


def _busy_window(
    kind: str,
    ticket: Ticket,
    window: tuple[datetime, datetime],
    name: str | None,
    document: str | None,
) -> dict[str, str | None]:
    start, end = window
    aircraft = ticket.aircraft_code or str((ticket.payload or {}).get("aircraft") or "")
    return {
        "kind": kind,
        "code": ticket.code,
        "aircraft": aircraft,
        "name": name,
        "document": document,
        "start": start.strftime("%Y-%m-%dT%H:%M:%S"),
        "end": end.strftime("%Y-%m-%dT%H:%M:%S"),
    }


HANGAR_INCIDENT_CODE = "hangar_incident"
NO_EDIT_MESSAGE = "No tienes permiso para editar este tipo de registro."
NO_STATUS_MESSAGE = "No tienes permiso para cambiar el estado de este tipo de registro."
OPERATION_STATUS_MESSAGE = "Gerencia General gestiona los estados de la operación."
CREW_OWN_DUTIES_MESSAGE = (
    "Solo puedes registrar lo que corresponde a tu rol. Esto es de otro rol: {labels}."
)
STEP_WRITE_FIELDS = frozenset({"payload", "comment"})
TICKET_MANAGEMENT_ROLES = frozenset({"superuser", "executive", "admin"})
EXPIRED_MESSAGE = (
    "La operación expiró porque su fecha pasó sin iniciarse. "
    "Gerencia la reprograma con una fecha nueva o la anula."
)
EXPIRED_TARGET_MESSAGE = "Una operación expirada solo se reprograma con una fecha nueva o se anula."
EXPIRE_BY_HAND_MESSAGE = "La operación pasa sola a «Expirada» cuando su fecha vence sin iniciarse."
SEAL_MESSAGE = (
    "El cierre de la operación lo registra Gerencia General, "
    "cuando el trabajo y las firmas están listos."
)


def held_for_step_write(held: frozenset[str], fields: Any) -> frozenset[str]:
    """A higher permission may fill another role's step, including a field locked to that role.

    Loose fields keep their own edit permission. A signature is not a payload write.
    """
    if PERM_DECIDE_ANY not in held:
        return held
    # One grant per field. Adding the shared permission would also open loose
    # fields that happen to use it (the FBO flag is not a step).
    extra = {
        f"{STEP_GRANT_PREFIX}{field.key}"
        for field in fields
        if getattr(field, "edit_permission", None)
        and str(getattr(field, "step_code", None) or "").strip()
    }
    return held | frozenset(extra) if extra else held


def fields_open_to(held: frozenset[str], fields: Any, *, unrestricted: bool) -> frozenset[str]:
    """Permissions used to judge a payload write.

    tickets.correct may change any component. It does not hand the caller another role's step:
    that path stays in decide(). Loose fields and step fields are both writable here.
    """
    base = held_for_step_write(held, fields)
    if not unrestricted:
        return base
    extra = {
        str(field.edit_permission) for field in fields if getattr(field, "edit_permission", None)
    }
    return base | frozenset(extra) if extra else base


def _may_record_step(step: Any, principal: Principal) -> bool:
    """The step's role, the other flight-crew seat, or an editor who may decide for another role.

    Ground support stays with that role at every base. A signature stays with its role.
    Captain and copilot share the operational steps: there is no separate operations desk.
    Decide-any without edit rights does not take another cargo's step. Gerencia General
    opens the flight and does not fill the crew's steps.
    """
    if step.requires_signature:
        return step.role_id is None or step.role_id == principal.role_id
    if step.role_id is None or step.role_id == principal.role_id:
        return True
    if shares_operational_step(
        principal.role_code, getattr(step, "role_code", None), signature=False
    ):
        return True
    return PERM_DECIDE_ANY in principal.permissions and PERM_EDIT in principal.permissions


def _money_of(ticket: Ticket) -> Money | None:
    if ticket.amount is None:
        return None
    return Money(
        amount=ticket.amount,
        currency=ticket.currency or "",
        currency_name=ticket.currency_name or "",
        rate=ticket.rate or Decimal(1),
        amount_base=ticket.amount_base or Decimal(0),
        base_currency=ticket.base_currency or "",
        rated_at=ticket.rated_at or datetime.now(timezone.utc),
        rate_source=ticket.rate_source or "base",
    )


def _money_columns(money: Money | None) -> dict[str, Any]:
    if money is None:
        return dict.fromkeys(
            (
                "amount",
                "currency",
                "currency_name",
                "rate",
                "amount_base",
                "base_currency",
                "rated_at",
                "rate_source",
            )
        )
    return {
        "amount": money.amount,
        "currency": money.currency,
        "currency_name": money.currency_name,
        "rate": money.rate,
        "amount_base": money.amount_base,
        "base_currency": money.base_currency,
        "rated_at": money.rated_at,
        "rate_source": money.rate_source,
    }


# What each means of payment asks for before the expense can be verified.
EXPENSE_PAYMENT_PROOF = {
    "mobile": "Adjunta el comprobante de pago móvil antes de verificar el gasto.",
    "cash": "Adjunta el recibido de efectivo antes de verificar el gasto.",
    "transfer": "Adjunta el comprobante de transferencia antes de verificar el gasto.",
    "card": "Adjunta el comprobante de la tarjeta de crédito antes de verificar el gasto.",
    "other": "Adjunta el comprobante del pago antes de verificar el gasto.",
}


class TicketService(PeriodLockMixin, ProjectService[Ticket]):
    repository: TicketRepository
    periods: ReconciliationPeriodRepository
    closings: TicketClosingRepository
    supports: TicketSupportRepository
    types: TicketTypeRepository
    catalog: CatalogItemRepository
    roles: RoleRepository
    users: UserRepository
    rules: BusinessRuleRepository
    extractions: TicketExtractionRepository
    events: AuditEventRepository

    filter_whitelist = frozenset(
        {
            "code",
            "status_code",
            "type_code",
            "parent_id",
            "assigned_role_id",
            "assigned_user_id",
            "is_root",
            "open",
            "aircraft",
            "mine",
            "from",
            "to",
        }
    )
    search_fields = ["code", "title", "control_number"]
    list_budget = "heavy_list"

    # ------------------------------------------------------------------ filters

    def get_filters(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        incoming = super().get_filters(filters)
        applied: dict[str, Any] = {}
        for key, value in incoming.items():
            if key == "code":
                applied["code"] = str(value).strip()
            elif key == "status_code":
                applied["status__code"] = value
            elif key == "type_code":
                applied["type__code"] = value
            elif key == "is_root":
                applied["type__is_root"] = value
            elif key == "open":
                applied["status__is_final"] = not value
            elif key == "aircraft":
                applied["aircraft_code"] = str(value).strip().upper()
            elif key in ("from", "to"):
                suffix = "gte" if key == "from" else "lte"
                applied[f"accounting_date__{suffix}"] = self._date_filter(key, value)
            elif key == "mine":
                if value:
                    applied["mine"] = True
            else:
                applied[key] = value
        return applied

    @staticmethod
    def _date_filter(key: str, value: Any) -> date:
        if isinstance(value, date) and not isinstance(value, datetime):
            return value
        try:
            return date.fromisoformat(str(value))
        except ValueError:
            raise TicketError("validation", "Fecha no válida. Usa AAAA-MM-DD.", field=key) from None

    # ------------------------------------------------------------------ helpers

    @property
    def held(self) -> frozenset[str]:
        return self.principal.permissions

    async def _hooks(self, event: TicketEvent, ticket: Ticket, **extra: Any) -> None:
        context = TicketContext(self, ticket, ticket.type, event, extra)
        for hook in TICKET_HOOKS[event]:
            await hook(context)

    async def _reject_if_locked(self, ticket: Ticket, attempt: str) -> None:
        """A ticket in a final state is immutable, whoever asks (not even decide_any). So is
        an expense whose accounting period was closed by the reconciliation."""
        if ticket.status.is_final:
            await self.repository.record_denied(ticket, attempt)
            raise TicketError("locked", f"{ticket.code} está cerrado y no admite cambios.")
        await self._reject_if_period_closed(ticket, attempt)

    async def _scoped(self, record_id: UUID, lock: bool = False, fresh: bool = False) -> Ticket:
        ticket = (
            await self.repository.get_locked(record_id, fresh=fresh)
            if lock
            else await self.repository.get(record_id)
        )
        if ticket is None:
            raise NotFoundException(f"id={record_id} no encontrado")
        return ticket

    def _require_edit(self, ticket_type: TicketType) -> None:
        if not can_edit(self.held, ticket_type.code):
            raise TicketError("forbidden", NO_EDIT_MESSAGE)

    def _may_write(self, ticket_type: TicketType, body: dict[str, Any]) -> bool:
        """Edit rights, a correction, the client-request revision, or decide-any on the payload.

        tickets.correct changes the status or any component. It does not register a step.
        tickets.decide_any accepts another role's step. It may save that step's answers
        and a comment. It does not retitle, reassign or move the status.
        """
        if can_correct(self.held, ticket_type.code) or can_edit(self.held, ticket_type.code):
            return True
        if can_status(self.held, ticket_type.code) and set(body).issubset(
            {"status_code", "comment"}
        ):
            return True
        if self._may_revise_request(ticket_type, body):
            return True
        return PERM_DECIDE_ANY in self.held and set(body).issubset({"payload", "comment"})

    @staticmethod
    def _is_expired(ticket: Ticket) -> bool:
        return ticket.type.code == OPERATION_TYPE_CODE and ticket.status.code == OPERATION_EXPIRED

    @staticmethod
    def _expiry_target(
        ticket_type: TicketType,
        before: TicketTypeStatus,
        target: TicketTypeStatus | None,
        payload: dict[str, Any],
        changed: set[str],
    ) -> TicketTypeStatus | None:
        """Nobody moves an operation into «Expirada» by hand. Out of it, Gerencia cancels or
        sets a new date; the new date alone sends it back to «Programada»."""
        if ticket_type.code != OPERATION_TYPE_CODE:
            return target
        if target is not None and target.code == OPERATION_EXPIRED:
            raise TicketError("validation", EXPIRE_BY_HAND_MESSAGE, "status_code")
        if before.code != OPERATION_EXPIRED:
            return target
        if target is not None and not (target.is_final and not target.counts_as_committed):
            if target.code != OPERATION_PLANNED:
                raise TicketError("validation", EXPIRED_TARGET_MESSAGE, "status_code")
        if target is None and "date" not in changed:
            return None
        if target is None or target.code == OPERATION_PLANNED:
            if past_operation_date(payload, caracas_today()):
                raise TicketError("validation", PAST_DATE, "date")
            return ticket_type.status_by_code(OPERATION_PLANNED)
        return target

    def _crew_limited(self, ticket: Ticket) -> bool:
        """Captain and copilot write only their own duties. An expense they opened stays
        theirs to fix until Administración verifies or rejects it."""
        if self.principal.role_code not in FLIGHT_CREW:
            return False
        own_expense = (
            ticket.type.code == "expense"
            and ticket.created_by_id == self.principal.user_id
            and not ticket.status.is_final
        )
        return not own_expense

    def _reject_foreign(self, ticket_type: TicketType, keys: list[str]) -> None:
        foreign = foreign_fields(
            ticket_type.fields,
            ticket_type.steps,
            keys,
            role_id=self.principal.role_id,
            role_code=self.principal.role_code,
            held=self.held,
            free_keys=(
                self._crew_route_keys(ticket_type)
                if self.principal.role_code in FLIGHT_CREW
                else ()
            ),
        )
        if foreign:
            raise TicketError(
                "forbidden", CREW_OWN_DUTIES_MESSAGE.format(labels=", ".join(foreign))
            )

    @staticmethod
    def _crew_route_keys(ticket_type: TicketType) -> frozenset[str]:
        """The route as flown on an air operation. Nothing else of the client request."""
        return CREW_ROUTE_KEYS if ticket_type.code == OPERATION_TYPE_CODE else frozenset()

    def _crew_route_held(self, ticket_type: TicketType) -> frozenset[str]:
        """Opens the route fields to the crew. `foreign_fields` then rejects any other
        field those permissions would also open."""
        keys = self._crew_route_keys(ticket_type)
        extra = {
            str(field.edit_permission)
            for field in ticket_type.fields
            if field.key in keys and getattr(field, "edit_permission", None)
        }
        return fields_open_to(self.held, ticket_type.fields, unrestricted=False) | extra

    def _may_revise_request(self, ticket_type: TicketType, body: dict[str, Any]) -> bool:
        """Gerencia General corrects the client request without editing the rest of the ticket."""
        if ticket_type.code != OPERATION_TYPE_CODE or PERM_OPERATION_REQUEST not in self.held:
            return False
        return set(body).issubset({"payload", "client_id"})

    def _payload_failure(self, result: PayloadResult, ticket_type: TicketType) -> None:
        labels = ticket_type.field_labels()
        if result.errors:
            required = missing_labels(result.errors, labels)
            if required and len(required) == len(result.errors):
                detail = f"Faltan campos obligatorios: {', '.join(required)}."
            else:
                names = ", ".join(labels.get(k, k) for k in result.errors)
                detail = f"Revisa los campos marcados: {names}."
            raise TicketError("validation", detail, errors=result.errors)
        if result.forbidden:
            names = ", ".join(result.forbidden.values())
            raise TicketError(
                "forbidden",
                f"No tienes permiso para editar: {names}.",
                errors={k: "Sin permiso para editar este campo" for k in result.forbidden},
            )

    async def _catalogs_for(self, ticket_type: TicketType, keys: Any) -> dict[str, set[str]]:
        return {
            name: await self.catalog.active_codes(name)
            for name in catalogs_needed(ticket_type.fields, keys)
        }

    async def _fbo_service_owners(
        self, ticket_type: TicketType, incoming: Mapping[str, Any]
    ) -> dict[str, str | None] | None:
        if not {"fbo_services", "fbo_name"} & set(incoming):
            return None
        if not any(field.key == "fbo_services" for field in ticket_type.fields):
            return None
        return await self.catalog.active_extras("fbo_services")

    async def _aircraft_errors(
        self, ticket_type: TicketType, result: PayloadResult
    ) -> dict[str, str]:
        """Marca, modelo y matrícula coherentes (solo los tipos que llevan marca y modelo)."""
        brand = ticket_type.field_by_role(FieldRole.AIRCRAFT_BRAND.value)
        model = ticket_type.field_by_role(FieldRole.AIRCRAFT_MODEL.value)
        if brand is None or model is None or not (brand.catalog and model.catalog):
            return {}
        aircraft = ticket_type.field_by_role(FieldRole.AIRCRAFT.value)
        keys = AircraftKeys(brand.key, model.key, aircraft.key if aircraft else None)
        if not ({keys.brand, keys.model, keys.aircraft} & result.changed):
            return {}
        return aircraft_coherence_errors(
            keys,
            result.payload,
            result.changed,
            brands=await self.catalog.active_codes(brand.catalog),
            models=await self.catalog.active_extras(model.catalog),
            fleet=(
                await self.catalog.active_extras(aircraft.catalog)
                if aircraft and aircraft.catalog
                else {}
            ),
        )

    async def _checked_payload(
        self,
        ticket_type: TicketType,
        incoming: dict[str, Any],
        *,
        existing: dict[str, Any] | None,
        creating: bool,
        held: frozenset[str],
    ) -> PayloadResult:
        if ticket_type.code == "technical_report" and incoming.get("has_finding") is False:
            if not str(incoming.get("description") or "").strip():
                incoming = {**incoming, "description": "Sin novedad"}
        # Derived fields are stamped after validation. A client that echoes them
        # must not be rejected for writing a read-only field.
        derived = {
            item.key
            for item in ticket_type.fields
            if item.read_only
            and (
                item.key == "scope"
                or item.role in {FieldRole.AIRCRAFT_BRAND.value, FieldRole.AIRCRAFT_MODEL.value}
            )
        }
        if derived:
            incoming = {key: value for key, value in incoming.items() if key not in derived}
        catalogs = await self._catalogs_for(ticket_type, incoming.keys())
        owners = await self._fbo_service_owners(ticket_type, incoming)
        result = validate_payload(
            ticket_type.fields,
            incoming,
            existing=existing,
            creating=creating,
            held=held,
            catalogs=catalogs,
            service_owners=owners,
        )
        if not result.errors and not result.forbidden:
            link = await self._stamp_aircraft_link(ticket_type, result.payload)
            if link is not None:
                result.errors[link[0]] = link[1]
            else:
                result.errors.update(await self._aircraft_errors(ticket_type, result))
        route_keys = {
            "origin",
            "destination",
            "return_airport",
            "service_condition",
            "date",
            "departure_time",
            "stops",
            "destination_date",
            "destination_time",
            "return_date",
            "return_time",
            "return_arrival_date",
            "return_arrival_time",
            "return_origin",
            "return_destination",
            "leg_alternates",
            "overnight_date",
            "overnight_from",
            "overnight_from_time",
            "overnight_until",
            "overnight_until_time",
            "exclusive_hold",
            "service_type",
            "regime",
        }
        if ticket_type.code == OPERATION_TYPE_CODE and (creating or route_keys & result.changed):
            ordered = route_order_problem(result.payload)
            if ordered and ordered[0] not in result.errors:
                result.errors[ordered[0]] = ordered[1]
            data = result.payload
            alternate_pairs = [
                (row["airport"], row.get("alternateAirport"))
                for row in parse_stops(data.get("stops"))
                if row.get("alternateAirport")
            ]
            for row in parse_stops(data.get("leg_alternates")):
                if row.get("leg") == "destination":
                    alternate_pairs.append((data.get("destination"), row["airport"]))
                elif row.get("leg") == "return_destination":
                    alternate_pairs.append(
                        (
                            data.get("return_airport") or data.get("return_destination"),
                            row["airport"],
                        )
                    )
            if alternate_pairs:
                known = await self.catalog.active_codes("airports")
                if any(
                    alternate not in known or alternate == destination
                    for destination, alternate in alternate_pairs
                ):
                    result.errors["leg_alternates"] = (
                        "El alterno debe ser un aeropuerto válido distinto de su destino."
                    )
        self._payload_failure(result, ticket_type)
        await self._stamp_scope(ticket_type, result.payload)
        await self._guard_route(
            ticket_type,
            result.payload,
            check_date=creating
            or ("date" in result.changed and not arrival_confirmed(result.payload)),
        )
        if (
            ticket_type.code == OPERATION_TYPE_CODE
            and creating
            and "planned_fuel" in result.changed
        ):
            self._default_ground_fuel(result.payload, {})
        stamp_headcount(ticket_type.fields, result.payload)
        if result.payload.get("passenger_mode") != MODE_PEOPLE:
            await self._guard_seats(ticket_type, result.payload)
        confirmed_route = (
            route_confirmation(result.payload) if ticket_type.code == OPERATION_TYPE_CODE else None
        )
        if confirmed_route and all(
            result.payload.get(key) == confirmed_route[key]
            for key in ("actual_departure", "actual_arrival")
        ):
            result.payload.update(confirmed_route)
        else:
            problem = flight_time_problem(result.payload)
            if problem:
                raise TicketError("validation", problem, field=ARRIVAL_KEY)
        stamp_actt(result.payload)
        return result

    # ------------------------------------------------------------------ derived values

    @staticmethod
    def _default_ground_fuel(payload: dict[str, Any], before: dict[str, Any]) -> None:
        """Planning proposes the quantity until ground support confirms its own record."""
        planned = payload.get("planned_fuel") or 0
        old_quantity = before.get("fuel_quantity")
        if old_quantity and old_quantity != before.get("planned_fuel"):
            return
        requested = (
            isinstance(planned, (int, float))
            and planned > 0
            and payload.get("off_base") is not True
        )
        payload["fuel_requested"] = requested
        if requested:
            payload["fuel_quantity"] = planned
        else:
            payload.pop("fuel_quantity", None)

    async def _stamp_aircraft_link(
        self, ticket_type: TicketType, payload: dict[str, Any]
    ) -> tuple[str, str] | None:
        """Brand and model follow the tail. The regime follows the sheet."""
        brand = ticket_type.field_by_role(FieldRole.AIRCRAFT_BRAND.value)
        model = ticket_type.field_by_role(FieldRole.AIRCRAFT_MODEL.value)
        aircraft = ticket_type.field_by_role(FieldRole.AIRCRAFT.value)
        if aircraft is None or not aircraft.catalog:
            return None
        regime = next(
            (item for item in ticket_type.fields if item.catalog == "flight_regimes"), None
        )
        sheets = await self.catalog.active_extras("aircraft_sheets")
        error = align_aircraft_link(
            payload,
            aircraft_key=aircraft.key,
            brand_key=brand.key if brand else None,
            model_key=model.key if model else None,
            regime_key=regime.key if regime else None,
            fleet=await self.catalog.active_extras(aircraft.catalog),
            models=(
                await self.catalog.active_extras(model.catalog) if model and model.catalog else {}
            ),
            sheets=sheets,
        )
        if error is not None:
            return error
        governing = next((item for item in ticket_type.fields if item.key == "governing_rav"), None)
        copy_regime(
            payload,
            regime_key=regime.key if regime else None,
            governing_key=governing.key if governing else None,
        )
        captain = next(
            (item for item in ticket_type.fields if item.catalog == f"users:{ROLE_PILOT}"), None
        )
        copilot = next(
            (item for item in ticket_type.fields if item.catalog == f"users:{ROLE_COPILOT}"), None
        )
        fill_sheet_people(
            payload,
            aircraft_key=aircraft.key,
            captain_key=captain.key if captain else None,
            copilot_key=copilot.key if copilot else None,
            sheets=sheets,
            captains=await self.catalog.active_codes(f"users:{ROLE_PILOT}"),
            copilots=await self.catalog.active_codes(f"users:{ROLE_COPILOT}"),
        )
        return None

    async def _stamp_scope(self, ticket_type: TicketType, payload: dict[str, Any]) -> None:
        """Read-only scope: international as soon as one point is an international airport."""
        field = next((item for item in ticket_type.fields if item.key == "scope"), None)
        if field is None or not field.read_only:
            return
        extras = await self.catalog.active_extras(AIRPORTS_CATALOG)
        payload["scope"] = scope_for(operation_points(payload), extras)

    async def _guard_route(
        self, ticket_type: TicketType, payload: dict[str, Any], *, check_date: bool = True
    ) -> None:
        """Date, regime, return airport and runway. An uncontrolled field only warns."""
        if ticket_type.code != OPERATION_TYPE_CODE:
            return
        for problem in (
            past_operation_date(payload, caracas_today()) if check_date else None,
            regime_service_problem(payload, await self.catalog.active_extras("service_types")),
            return_airport_problem(payload),
        ):
            if problem:
                raise TicketError("validation", problem[1], field=problem[0])
        points = operation_points(payload)
        aircraft = payload.get("aircraft")
        tail = aircraft.strip().upper() if isinstance(aircraft, str) else None
        model = payload.get("aircraft_model")
        model_code = model.strip() if isinstance(model, str) else None
        blocked = blocked_airport(tail, points, model_code)
        if blocked and tail:
            raise TicketError(
                "validation", runway_message(tail, blocked, model_code), field="origin"
            )

    async def _exclusive_people(self, ticket: Ticket, payload: dict[str, Any]) -> None:
        """The named list is who flies. Saving the form does not erase it or cap it."""
        births = await self.repository.passenger_birth_dates(ticket.id)
        if not births:
            return
        payload["passenger_mode"] = MODE_PEOPLE
        write_people_counts(payload, births, flight_day(payload))

    async def _guard_seats(self, ticket_type: TicketType, payload: dict[str, Any]) -> None:
        """The age-group total cannot pass the passenger seats on the sheet."""
        if ticket_type.code != OPERATION_TYPE_CODE:
            return
        aircraft = payload.get("aircraft")
        count = payload.get("passengers")
        if not isinstance(aircraft, str) or not isinstance(count, int):
            return
        tail = aircraft.strip().upper()
        sheets = await self.catalog.active_extras("aircraft_sheets")
        limit = seat_limit(sheets.get(tail))
        if limit is None or count <= limit:
            return
        raise TicketError("validation", seat_message(tail, count, limit), field="passengers_adults")

    async def _named_crew(self, name: Any, role_code: str) -> AppUser | None:
        if not isinstance(name, str) or not name.strip():
            return None
        return await self.repository.active_user_named(name.strip(), role_code)

    async def _link_flight(self, ticket: Ticket, type_code: str) -> None:
        """The operation is one calendar event, with the captain as responsible."""
        if type_code != OPERATION_TYPE_CODE:
            return
        if ticket.status.code == "cancelled":
            calendar = CalendarEventRepository(self.repository.session)
            event = await calendar.flight_for(ticket.id)
            if event is not None:
                await calendar.delete(event)
                await calendar.flush()
            return
        payload = dict(ticket.payload or {})
        bounds = flight_bounds(payload, ZoneInfo(get_settings().BUSINESS_TIMEZONE))
        if bounds is None:
            return
        starts, ends = bounds
        people: list[AppUser] = []
        seen: set[Any] = set()
        for user in (
            await self._named_crew(payload.get("captain"), ROLE_PILOT),
            await self._named_crew(payload.get("copilot"), ROLE_COPILOT),
        ):
            if user is not None and user.id not in seen:
                seen.add(user.id)
                people.append(user)
        if ticket.assigned_user_id is not None and ticket.assigned_user_id not in seen:
            extra = await self.repository.user(ticket.assigned_user_id)
            if extra is not None and extra.is_active:
                people.append(extra)
        calendar = CalendarEventRepository(self.repository.session)
        event = await calendar.flight_for(ticket.id)
        if event is None:
            event = CalendarEvent(
                title=flight_title(ticket.code, payload),
                starts_at=starts,
                ends_at=ends,
                remind_minutes=60,
                notes=flight_notes(payload),
                ticket_id=ticket.id,
                created_by_id=self.principal.user_id,
                created_by_name=self.principal.full_name,
            )
            event.assignees = [CalendarEventAssignee(user_id=user.id, user=user) for user in people]
            calendar.add(event)
        else:
            event.title = flight_title(ticket.code, payload)
            if event.starts_at != starts:
                event.reminded_at = None
            event.starts_at = starts
            event.ends_at = ends
            event.notes = flight_notes(payload)
            event.assignees = [CalendarEventAssignee(user_id=user.id, user=user) for user in people]
        await calendar.flush()

    async def availability(
        self,
        aircraft: str | None,
        documents: list[str],
        exclude_id: Any | None,
    ) -> dict[str, list[dict[str, str | None]]]:
        """Open flights that already take this tail, or these people, at some hour."""
        repo = TicketPassengerRepository(self.repository.session)
        keys: list[str] = []
        seen_keys: set[str] = set()
        for raw in documents:
            key = person_document_key(raw, None)
            if key and key not in seen_keys:
                seen_keys.add(key)
                keys.append(key)
        if "passengers.view" not in self.held:
            keys.clear()
        elif exclude_id is not None:
            for row in await repo.manifest(exclude_id):
                if (
                    row.document_key
                    and row.anonymized_at is None
                    and row.document_key not in seen_keys
                ):
                    seen_keys.add(row.document_key)
                    keys.append(row.document_key)
        windows: list[dict[str, str | None]] = []
        tail = (aircraft or "").strip().upper()
        if tail:
            for item in await self.repository.open_on_tail(tail, exclude_id):
                for window in aircraft_spans(item.payload or {}):
                    windows.append(_busy_window("aircraft", item, window, None, None))
            global_reason = await self.airworthiness.global_reason(tail)
            if global_reason:
                windows.append(
                    {
                        "kind": "aircraft",
                        "code": global_reason,
                        "aircraft": tail,
                        "name": None,
                        "document": None,
                        "start": "1900-01-01T00:00:00",
                        "end": "9999-12-31T23:59:59",
                    }
                )
            for start, end, title in await self.airworthiness.calendar_windows(tail):
                windows.append(
                    {
                        "kind": "aircraft",
                        "code": title,
                        "aircraft": tail,
                        "name": None,
                        "document": None,
                        "start": start.strftime("%Y-%m-%dT%H:%M:%S"),
                        "end": end.strftime("%Y-%m-%dT%H:%M:%S"),
                    }
                )
        if keys:
            for passenger, ticket in await repo.open_trips(keys, exclude_id):
                window = occupation(ticket.payload or {})
                if window is None:
                    continue
                windows.append(
                    _busy_window(
                        "passenger",
                        ticket,
                        window,
                        passenger.full_name,
                        passenger.document_key,
                    )
                )
        return {"windows": windows}

    async def _reject_double_booking(
        self,
        ticket_type: TicketType,
        payload: dict[str, Any],
        aircraft: str | None,
        exclude_id: Any | None,
        *,
        check_availability: bool = True,
    ) -> None:
        if ticket_type.code != OPERATION_TYPE_CODE or not aircraft:
            return
        if check_availability:
            await self.airworthiness.require_available(aircraft, payload)
        spans = aircraft_spans(payload)
        if not spans:
            return
        others = await self.repository.open_on_tail(aircraft, exclude_id)
        taken = next(
            (
                (item, window)
                for item in others
                for window in aircraft_spans(item.payload or {})
                if any(overlaps(span, window) for span in spans)
            ),
            None,
        )
        if taken is not None:
            item, window = taken
            raise TicketError(
                "validation",
                occupied_message(aircraft, item.code, item.payload or {}, window),
                field="departure_time",
            )

    def _reject_service(self, payload: dict[str, Any], passenger_count: int | None) -> None:
        problem = service_problem(payload, passenger_count)
        if problem:
            raise TicketError("validation", problem[1], field=problem[0])

    async def _reject_busy_passengers(
        self,
        ticket_type: TicketType,
        payload: dict[str, Any],
        people: list[dict[str, Any]] | None,
        exclude_id: Any | None,
    ) -> None:
        """A person already seated on another open flight cannot board this one at the same time."""
        if ticket_type.code != OPERATION_TYPE_CODE:
            return
        window = occupation(payload)
        if window is None:
            return
        repo = TicketPassengerRepository(self.repository.session)
        if people is None:
            if exclude_id is None:
                return
            seated = [
                (row.full_name, row.document_key)
                for row in await repo.manifest(exclude_id)
                if row.document_key and row.anonymized_at is None
            ]
        else:
            seated = []
            for item in people:
                raw = item.model_dump() if hasattr(item, "model_dump") else item
                if not isinstance(raw, dict):
                    continue
                key = person_document_key(raw.get("document"), raw.get("passport_number"))
                if not key:
                    continue
                name = " ".join(str(raw.get("full_name") or "").split()) or key
                seated.append((name, key))
        if not seated:
            return
        trips = await repo.open_trips([key for _, key in seated], exclude_id)
        by_key: dict[str, list[tuple[Any, Ticket]]] = {}
        for passenger, ticket in trips:
            by_key.setdefault(passenger.document_key, []).append((passenger, ticket))
        for name, key in seated:
            for _passenger, ticket in by_key.get(key, []):
                other = occupation(ticket.payload or {})
                if other is None or not overlaps(window, other):
                    continue
                aircraft = ticket.aircraft_code or str((ticket.payload or {}).get("aircraft") or "")
                raise TicketError(
                    "validation",
                    passenger_busy_message(name, aircraft, ticket.code, ticket.payload or {}),
                    field="departure_time",
                )

    async def _official_quote(self, currency: str):
        try:
            return await get_exchange_rate(get_settings(), currency)
        except ExchangeRateUnavailable:
            return None

    async def _value_money(
        self,
        ticket_type: TicketType,
        payload: dict[str, Any],
        parent: Ticket | None,
        previous: Money | None,
    ) -> Money | None:
        amount_field = ticket_type.field_by_role(FieldRole.AMOUNT.value)
        if amount_field is None:
            return None
        currency_field = ticket_type.field_by_role(FieldRole.CURRENCY.value)
        currency = payload.get(currency_field.key) if currency_field else None
        name = await self.catalog.name_of(CURRENCY_CATALOG, currency) if currency else None
        code = (str(currency).strip().upper() if currency else "") or "USD"
        raw_amount = payload.get(amount_field.key)
        blank = raw_amount is None or (isinstance(raw_amount, str) and not raw_amount.strip())
        manual = payload.get(EXCHANGE_RATE_KEY)
        parent_rate = (parent.payload or {}).get(EXCHANGE_RATE_KEY) if parent else None
        if not blank and previous is not None and previous.currency != code:
            # The number frozen on the payload belonged to the previous currency.
            payload.pop(EXCHANGE_RATE_KEY, None)
            manual = None
        stored = await self._stored_quotes(ticket_type, payload) if not blank else None
        if not blank and code == "EUR":
            manual = await self._eur_rate(payload, manual, amount_field.key, stored)
            parent_rate = None
        elif not blank and code == "VES":
            manual = await self._ves_rate(
                payload, manual, parent_rate, None if stored is None else stored[0]
            )
        result = resolve_money(
            amount_value=raw_amount,
            currency=currency,
            currency_name=name,
            manual_rate=manual,
            parent_rate=parent_rate,
            previous=previous,
        )
        if result.error:
            raise TicketError("validation", result.error, field=amount_field.key)
        return result.money

    async def _stored_quotes(
        self, ticket_type: TicketType, payload: dict[str, Any]
    ) -> tuple[float, float] | None:
        """Bolivars per USD and per EUR written for the expense date. None if that day has none."""
        day = self._accounting_date(
            ticket_type,
            payload,
            datetime.now(ZoneInfo(get_settings().BUSINESS_TIMEZONE)).date(),
        )
        item = await self.catalog.get_by_catalog_code(DAILY_RATES_CATALOG, day.isoformat())
        if item is None or not item.is_active:
            return None
        return quotes_from_extra(item.extra)

    async def _ves_rate(
        self, payload: dict[str, Any], manual: Any, parent_rate: Any, stored_usd: float | None
    ) -> Any:
        """Bs per USD: the expense, else the day's quote, else the parent, else official.

        The quote is written on the expense so the next save freezes it. A rate already
        stored on an old operation is used only when that day has no quote.
        """
        own = to_decimal(manual)
        if own is not None and own > 0:
            return manual
        if stored_usd is not None and stored_usd > 0:
            payload[EXCHANGE_RATE_KEY] = stored_usd
            return stored_usd
        inherited = to_decimal(parent_rate)
        if inherited is not None and inherited > 0:
            return manual
        quote = await self._official_quote("USD")
        if quote is None:
            return manual
        payload[EXCHANGE_RATE_KEY] = quote.rate
        return quote.rate

    async def _eur_rate(
        self,
        payload: dict[str, Any],
        manual: Any,
        amount_key: str,
        stored: tuple[float, float] | None,
    ) -> Any:
        """Euros per one dollar. A failed official read is refused; nothing is invented."""
        frozen = to_decimal(manual)
        if frozen is not None and frozen > 0:
            return manual
        if stored is not None:
            per_base = eur_per_usd(Decimal(str(stored[0])), Decimal(str(stored[1])))
            payload[EXCHANGE_RATE_KEY] = float(per_base)
            return per_base
        usd = await self._official_quote("USD")
        eur = await self._official_quote("EUR")
        if usd is None or eur is None:
            raise TicketError(
                "validation",
                "No hay tasa oficial en euros. No se inventa una tasa.",
                field=amount_key,
            )
        per_base = eur_per_usd(Decimal(str(usd.rate)), Decimal(str(eur.rate)))
        payload[EXCHANGE_RATE_KEY] = float(per_base)
        return per_base

    @staticmethod
    def _accounting_date(ticket_type: TicketType, payload: dict[str, Any], fallback: date) -> date:
        definition = ticket_type.field_by_role(FieldRole.ACCOUNTING_DATE.value)
        raw = payload.get(definition.key) if definition else None
        if not raw:
            return fallback
        try:
            return date.fromisoformat(str(raw))
        except ValueError:
            return fallback

    @staticmethod
    def _registration(ticket_type: TicketType, payload: dict[str, Any]) -> str | None:
        definition = ticket_type.field_by_role(FieldRole.AIRCRAFT.value)
        raw = payload.get(definition.key) if definition else None
        if not raw:
            return None
        registration = numbering.normalize_registration(raw)
        if registration is None:
            raise TicketError(
                "validation",
                "La matrícula solo admite letras y números, sin guiones ni espacios.",
                field=definition.key,
            )
        return registration

    async def _normalized_relations(
        self, ticket_type: TicketType, raw: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        allowed = set(ticket_type.relation_kinds or [])
        seen: set[tuple[str, str]] = set()
        relations: list[dict[str, Any]] = []
        for item in raw:
            kind, code = str(item["kind"]), str(item["code"]).strip()
            if kind not in allowed:
                raise TicketError(
                    "validation",
                    f"{ticket_type.name} no admite relaciones de tipo «{kind}».",
                    field="relations",
                )
            label = item.get("label")
            if kind in (RelationKind.AIRCRAFT.value, RelationKind.AIRPORT.value):
                name = await self.catalog.name_of(
                    AIRCRAFTS_CATALOG if kind == RelationKind.AIRCRAFT.value else AIRPORTS_CATALOG,
                    code,
                )
                if name is None:
                    raise TicketError(
                        "validation", f"La relación «{code}» no existe.", field="relations"
                    )
                label = name
            if (kind, code) in seen:
                continue
            seen.add((kind, code))
            relations.append({"kind": kind, "code": code, "label": label})
        return relations

    async def _derived_relations(
        self,
        ticket_type: TicketType,
        payload: dict[str, Any],
        aircraft_code: str | None,
        relations: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Add what the payload already says: the aircraft and any airport field."""
        allowed = set(ticket_type.relation_kinds or [])
        have = {(r["kind"], r["code"]) for r in relations}
        derived: list[tuple[str, str, str]] = []
        if aircraft_code and RelationKind.AIRCRAFT.value in allowed:
            derived.append((RelationKind.AIRCRAFT.value, aircraft_code, AIRCRAFTS_CATALOG))
        if RelationKind.AIRPORT.value in allowed:
            for definition in ticket_type.fields:
                value = payload.get(definition.key)
                if definition.catalog == AIRPORTS_CATALOG and value:
                    derived.append((RelationKind.AIRPORT.value, str(value), AIRPORTS_CATALOG))
        result = list(relations)
        for kind, code, catalog in derived:
            if (kind, code) in have:
                continue
            name = await self.catalog.name_of(catalog, code)
            if name is not None:
                result.append({"kind": kind, "code": code, "label": name})
                have.add((kind, code))
        return result

    async def _check_role(self, role_id: UUID | None) -> None:
        if role_id is None:
            return
        role = await self.roles.get(role_id)
        if role is None or not role.is_active:
            raise TicketError("validation", "El rol responsable no es válido.", "assigned_role_id")

    async def _check_user(self, user_id: UUID | None) -> None:
        if user_id is None:
            return
        user = await self.users.get(user_id)
        if user is None or not user.is_active:
            raise TicketError(
                "validation", "El responsable puntual no es válido.", "assigned_user_id"
            )

    async def read(self, id) -> Ticket:  # noqa: A002
        """One ticket, with whether its responsible person or role can open it."""
        ticket = await self._scoped(id)
        ticket.assignee_can_view = await self._assignee_can_view(ticket)
        return ticket

    async def assignees(self, id) -> list[AppUser]:  # noqa: A002
        """People the ticket can be handed to: active, and able to open it."""
        ticket = await self._scoped(id)
        code = ticket.type.code
        if not can_correct(self.held, code):
            raise TicketError("forbidden", NO_EDIT_MESSAGE)
        return [u for u in await self.users.active_users() if can_view(effective_codes(u), code)]

    async def _assignee_can_view(self, ticket: Ticket) -> bool | None:
        """None when nobody is responsible. The person wins over the role, as in the list."""
        if ticket.assigned_user_id is not None:
            user = await self.users.get(ticket.assigned_user_id)
            if user is None:
                return None
            return user.is_active and can_view(effective_codes(user), ticket.type.code)
        if ticket.assigned_role_id is not None:
            role = await self.roles.get(ticket.assigned_role_id)
            if role is None:
                return None
            return role.is_active and can_view(frozenset(role.permission_codes), ticket.type.code)
        return None

    # ------------------------------------------------------------------ rules

    async def _rule_state(
        self,
        ticket_type: TicketType,
        ticket_id: UUID | None,
        parent: Ticket | None,
        payload: dict[str, Any],
        amount_base: Decimal | None,
        attachments: int,
        previous_hits: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Evaluate the active rules of the type over a (prospective) ticket state."""
        rules = [
            RuleLike(
                id=str(r.id),
                name=r.name,
                field=r.field,
                operator=r.operator,
                value=r.value,
                action=r.action,
                message=r.message,
                route_limits=r.route_limits,
            )
            for r in await self.rules.active_for_type(ticket_type.id)
        ]
        item = ticket_type.field_by_role(FieldRole.ITEM.value)
        route = None
        if parent is not None:
            route = route_of(
                (parent.payload or {}).get(ROUTE_ORIGIN_KEY),
                (parent.payload or {}).get(ROUTE_DESTINATION_KEY),
            )
        facts = Facts(
            amount_base=amount_base,
            attachments=attachments,
            concept=str(payload.get(item.key)) if item and payload.get(item.key) else None,
            route=route,
            payload=payload,
        )
        hits, new_hits = merge_hits(previous_hits, evaluate(rules, facts))
        if ticket_type.code == OPERATION_TYPE_CODE:
            controls = await self.catalog.active_controls(AIRPORTS_CATALOG)
            hits, new_hits = apply_uncontrolled_hit(
                hits,
                new_hits,
                previous_hits,
                route_is_uncontrolled(payload, controls),
            )
        return hits, new_hits

    async def _record_new_hits(self, ticket: Ticket, new_hits: list[dict[str, Any]]) -> None:
        for hit in new_hits:
            await self.repository.record_rule_hit(ticket, hit)

    # ------------------------------------------------------------------ create

    async def create(self, payload, check_fields=None) -> Ticket:
        await self.airworthiness.lock()
        data = payload.model_dump() if hasattr(payload, "model_dump") else dict(payload)
        return await self._create_ticket(data, system=False)

    async def _create_ticket(self, data: dict[str, Any], *, system: bool) -> Ticket:
        code = str(data["type_code"])
        if not system and not can_create(self.held, code):
            raise TicketError("forbidden", "No tienes permiso para crear este tipo de registro.")
        ticket_type = await self.types.get_by_code(code)
        if ticket_type is None:
            raise TicketError("validation", "El tipo de ticket no existe.", "type_code")
        if not ticket_type.is_active:
            raise TicketError("validation", "Ese tipo de ticket está desactivado.", "type_code")

        parent: Ticket | None = None
        if data.get("parent_id"):
            parent = (
                await self.repository.get_internal(data["parent_id"])
                if system
                else await self._scoped(data["parent_id"], lock=True)
            )
            if parent is None:
                raise NotFoundException("parent no encontrado")
            await self._reject_if_locked(parent, "agregar trabajo a")
            if ticket_type.is_root:
                raise TicketError(
                    "validation", "Una operación no puede colgar de otro ticket.", "parent_id"
                )
            if ticket_type.code not in (parent.type.child_type_codes or []):
                raise TicketError(
                    "validation",
                    f"{parent.type.name} no admite «{ticket_type.name}» como trabajo asociado.",
                    "parent_id",
                )

        held = (
            frozenset(f.edit_permission for f in ticket_type.fields if f.edit_permission)
            if system
            else self.held
        )
        incoming = dict(data.get("payload") or {})
        if (
            not system
            and self.principal.role_code in FLIGHT_CREW
            and code in {"technical_report", "inac_permit"}
        ):
            self._reject_foreign(
                ticket_type, [key for key, value in incoming.items() if value is not None]
            )
        if parent is not None:
            incoming = inherit_parent_facts(
                {field.key for field in ticket_type.fields},
                incoming,
                {field.key for field in parent.type.fields},
                parent.payload,
            )
        checked = await self._checked_payload(
            ticket_type, incoming, existing=None, creating=True, held=held
        )
        body = checked.payload
        if code == OPERATION_TYPE_CODE and ticket_type.step_by_code("preflight"):
            if body.get("actual_departure") or body.get("actual_arrival"):
                raise TicketError(
                    "validation",
                    "Registra la verificación de prevuelo antes de confirmar el vuelo.",
                )
            body.setdefault("preflight_findings", [])
        elif (
            code == "technical_report"
            and parent is not None
            and (body.get("actual_departure") or body.get("actual_arrival"))
        ):
            if awaiting_departure(parent):
                await self.airworthiness.require_available(
                    parent.aircraft_code, parent.payload or {}
                )
            self._guard_preflight(parent)

        if not system:
            self._guard_expense(ticket_type, body, parent, set(incoming))
        money = await self._value_money(ticket_type, body, parent, None)
        accounting = self._accounting_date(ticket_type, body, numbering.business_today())
        await self._reject_if_date_in_closed_period(
            ticket_type, accounting, data.get("title") or ticket_type.name, "registrar un gasto en"
        )
        yy = numbering.year_suffix(accounting)
        registration = self._registration(ticket_type, body)

        await self._check_role(data.get("assigned_role_id"))
        assigned_user_id = data.get("assigned_user_id")
        if assigned_user_id is None and ticket_type.code == OPERATION_TYPE_CODE:
            captain = await self._named_crew(body.get("captain"), ROLE_PILOT)
            if captain is not None:
                assigned_user_id = captain.id
        await self._check_user(assigned_user_id)
        role_id = data.get("assigned_role_id") or ticket_type.default_role_id

        relations = await self._normalized_relations(
            ticket_type, [dict(r) for r in data.get("relations") or []]
        )
        aircraft_code = registration or next(
            (r["code"] for r in relations if r["kind"] == RelationKind.AIRCRAFT.value),
            parent.aircraft_code if parent else None,
        )
        relations = await self._derived_relations(ticket_type, body, aircraft_code, relations)
        if ticket_type.code == OPERATION_TYPE_CODE:
            seated = data.get("passengers") or []
            named = len(seated) if isinstance(seated, list) else 0
            self._reject_service(body, named)
            await self._reject_operation_documents(body, None)
        await self._reject_double_booking(ticket_type, body, aircraft_code, None)
        await self._reject_busy_passengers(ticket_type, body, data.get("passengers") or None, None)

        if ticket_type.is_root and registration:
            number = await self.repository.next_number(numbering.operation_series(registration, yy))
            ticket_code = numbering.operation_code(registration, number, yy)
        else:
            ticket_code = numbering.ticket_code(
                await self.repository.next_number(numbering.ticket_series())
            )
        control = None
        if ticket_type.is_root:
            control = numbering.control_number(
                await self.repository.next_number(numbering.control_series(yy)), yy
            )
            if any(f.key == CONTROL_NUMBER_FIELD for f in ticket_type.fields):
                body = {**body, CONTROL_NUMBER_FIELD: control}

        client_id = await self._checked_client(ticket_type, data.get("client_id"))
        hits, new_hits = await self._rule_state(
            ticket_type,
            None,
            parent,
            body,
            money.amount_base if money else None,
            0,
            [],
        )
        actor = self.principal
        created = await super().create(
            {
                "code": ticket_code,
                "control_number": control,
                "type_id": ticket_type.id,
                "title": data.get("title") or ticket_type.name,
                "status_id": ticket_type.initial_status.id,
                "parent_id": parent.id if parent else None,
                "assigned_role_id": role_id,
                "assigned_user_id": assigned_user_id,
                "created_by_id": actor.user_id,
                "created_by_name": actor.full_name,
                "due_at": data.get("due_at"),
                "payload": body,
                "relations": relations,
                "accounting_date": accounting,
                "aircraft_code": aircraft_code,
                "client_id": client_id,
                "rule_hits": hits,
                **_money_columns(money),
            }
        )
        await self._record_new_hits(created, new_hits)
        await self._hooks(TicketEvent.CREATED, created, system=system)
        if ticket_type.is_root and AUTO_REPORT_TYPE_CODE in (ticket_type.child_type_codes or []):
            await self._open_technical_report(created)
        if ticket_type.code == OPERATION_TYPE_CODE:
            await self._register_fixed_expenses(created)
            await self.airworthiness.sync_operation(created)
        # Opening the flight does not complete Planificación. That step is
        # registered on its own, the same as ground support or the crew.
        if not system:
            await self._link_flight(created, ticket_type.code)
        return created

    async def _checked_client(self, ticket_type: TicketType, client_id: UUID | None) -> UUID | None:
        if client_id is None:
            return None
        if not ticket_type.is_root:
            raise TicketError(
                "validation", "Solo una operación puede relacionarse con un cliente.", "client_id"
            )
        client = await self.clients.get(client_id)
        if client is None or not client.is_active:
            raise TicketError("validation", "El cliente no existe o está inactivo.", "client_id")
        return client.id

    async def _open_technical_report(self, operation: Ticket) -> None:
        """Every operation carries its technical report from birth, finding or not: it is
        left open, assigned to the pilot, and blocks the close until someone resolves it."""
        report_type = await self.types.get_by_code(AUTO_REPORT_TYPE_CODE)
        if report_type is None or not report_type.is_active:
            return
        pilot = await self.roles.get_by_code(AUTO_REPORT_ROLE_CODE)
        await self._create_ticket(
            {
                "type_code": AUTO_REPORT_TYPE_CODE,
                "title": AUTO_REPORT_TITLE.format(code=operation.code),
                "parent_id": operation.id,
                "assigned_role_id": pilot.id if pilot and pilot.is_active else None,
                "payload": dict(AUTO_REPORT_PAYLOAD),
            },
            system=True,
        )

    @staticmethod
    def _guard_expense(
        ticket_type: TicketType,
        payload: dict[str, Any],
        parent: Ticket | None,
        touched: set[str],
    ) -> None:
        """An expense belongs to its flight: a leg of the route and never before the ticket."""
        if ticket_type.code != EXPENSE_TYPE_CODE or parent is None:
            return
        leg = payload.get("leg")
        if leg and "leg" in touched and leg not in route_legs(parent.payload or {}):
            raise TicketError("validation", "Ese tramo no es de este vuelo.", "leg")
        definition = ticket_type.field_by_role(FieldRole.ACCOUNTING_DATE.value)
        if definition is None or definition.key not in touched or not payload.get(definition.key):
            return
        opened = parent.created_at.astimezone(ZoneInfo(get_settings().BUSINESS_TIMEZONE)).date()
        day = TicketService._accounting_date(ticket_type, payload, opened)
        if day < opened:
            raise TicketError(
                "validation",
                f"El gasto no puede ser anterior al ticket, abierto el {opened:%d/%m/%Y}.",
                definition.key,
            )

    async def expense_forecast(self, id) -> ExpenseForecast:  # noqa: A002
        """What the flight is expected to cost, for administration and ground support."""
        ticket = await self._scoped(id)
        if ticket.type.code != OPERATION_TYPE_CODE:
            raise NotFoundException("ticket no encontrado")
        sees_expenses = can_view(self.held, EXPENSE_TYPE_CODE) and not only_own_expenses(
            self.principal.role_code, self.principal.sees_full_ticket
        )
        if not sees_expenses and self.principal.role_code != "ground":
            raise TicketError("forbidden", "No tienes permiso para ver los gastos.")
        references = await self.repository.price_references(ticket.id, paid=sees_expenses)
        registered = await self.repository.registered_expenses(ticket.id, amounts=sees_expenses)
        return build_forecast(dict(ticket.payload or {}), references, registered)

    async def _register_fixed_expenses(self, operation: Ticket) -> None:
        """Create the child expense for each marked concept that has a catalog price.

        A concept without that price stays for someone to upload with a receipt.
        Saving the operation again does not open a second copy.
        """
        priced: dict[str, tuple[Decimal, str]] = {}
        names: dict[str, str] = {}
        for _flag, concept, _liters in (
            ("dosa_noted", "dosa", False),
            ("departure_fee_noted", "departure_tax", False),
            ("planned_fuel", "fuel", True),
            ("international_expenses", "international", False),
        ):
            row = await self.catalog.get_by_catalog_code("expense_concepts", concept)
            price = fixed_price(row.extra if row else None)
            if row is None or price is None:
                continue
            priced[concept] = price
            names[concept] = row.name
        wanted = concepts_to_register(dict(operation.payload or {}), set(priced))
        if not wanted:
            return
        children = await self.repository.children_of(operation.id, "expense")
        present = {
            str((child.payload or {}).get("concept") or "")
            for child in children
            if child.status.code != "rejected"
        }
        admin = await self.roles.get_by_code("admin")
        for concept in wanted:
            if concept in present:
                continue
            amount, currency = priced[concept]
            try:
                created = await self._create_ticket(
                    {
                        "type_code": "expense",
                        "title": f"{names[concept]} · {operation.code}",
                        "parent_id": operation.id,
                        "assigned_role_id": admin.id if admin and admin.is_active else None,
                        "payload": {
                            "concept": concept,
                            "amount": float(amount),
                            "currency": currency,
                            "notes": "Precio fijo del catálogo.",
                        },
                    },
                    system=True,
                )
            except (TicketError, NotFoundException):
                continue
            created.payload = {**(created.payload or {}), "source": "fixed"}
            flag_modified(created, "payload")
            hits, _new = await self._rule_state(
                created.type,
                created.id,
                operation,
                created.payload,
                created.amount_base,
                0,
                [],
            )
            created.rule_hits = hits

    # ------------------------------------------------------------------ update

    async def update(self, id, data) -> Ticket:  # noqa: A002
        await self.airworthiness.lock()
        body = data.model_dump(exclude_unset=True) if hasattr(data, "model_dump") else dict(data)
        ticket = await self._scoped(id, lock=True)
        ticket_type = ticket.type
        manages_ticket = self.principal.role_code in TICKET_MANAGEMENT_ROLES
        correcting = manages_ticket and can_correct(self.held, ticket_type.code)
        administration_duties = self.principal.role_code == "admin" and ticket_type.code in {
            OPERATION_TYPE_CODE,
            "technical_report",
            "inac_permit",
        }
        if not manages_ticket or administration_duties:
            if "status_code" in body:
                message = (
                    OPERATION_STATUS_MESSAGE
                    if ticket_type.code == OPERATION_TYPE_CODE
                    else NO_STATUS_MESSAGE
                )
                raise TicketError("forbidden", message)
            if not set(body).issubset(STEP_WRITE_FIELDS):
                raise TicketError("forbidden", NO_EDIT_MESSAGE)
        if not self._may_write(ticket_type, body) and set(body) != {"comment"}:
            raise TicketError("forbidden", NO_EDIT_MESSAGE)
        await self._reject_if_locked(ticket, "modificar")
        expired = self._is_expired(ticket)
        if expired and set(body) != {"comment"} and PERM_OPERATION_RESCHEDULE not in self.held:
            raise TicketError("forbidden", EXPIRED_MESSAGE)
        crew_duties_only = not correcting and self._crew_limited(ticket)
        own_expense = (
            ticket_type.code == "expense" and ticket.created_by_id == self.principal.user_id
        )
        # Its fields belong to no step: whoever may edit the incident corrects all of them.
        hangar_incident = ticket_type.code == HANGAR_INCIDENT_CODE
        own_duties_only = (not manages_ticket or administration_duties) and not (
            own_expense or hangar_incident
        )
        changed: set[str] = set()

        values: dict[str, Any] = {}
        followups: list[Any] = []
        payload_after = dict(ticket.payload or {})
        money_after = _money_of(ticket)
        before_status = ticket.status

        if body.get("title") is not None:
            values["title"] = body["title"].strip()
        if "due_at" in body:
            values["due_at"] = body["due_at"]
        if "client_id" in body:
            values["client_id"] = await self._checked_client(ticket_type, body.get("client_id"))

        if body.get("payload") is not None:
            if own_duties_only:
                existing = ticket.payload or {}
                self._reject_foreign(
                    ticket_type,
                    [k for k, v in body["payload"].items() if existing.get(k) != v],
                )
            payload_after, money_after = await self._apply_payload(
                ticket,
                ticket_type,
                body["payload"],
                values,
                held=self._crew_route_held(ticket_type) if crew_duties_only else None,
                unrestricted=correcting,
                changed=changed,
            )
            if crew_duties_only:
                self._reject_foreign(ticket_type, sorted(changed))

        if "relations" in body and body["relations"] is not None:
            relations = await self._normalized_relations(
                ticket_type, [dict(r) for r in body["relations"]]
            )
            values["relations"] = await self._derived_relations(
                ticket_type,
                payload_after,
                values.get("aircraft_code", ticket.aircraft_code),
                relations,
            )

        await self._reassign(ticket, body, values, followups)

        parent = await self.repository.get_internal(ticket.parent_id) if ticket.parent_id else None
        hits, new_hits = await self._rule_state(
            ticket_type,
            ticket.id,
            parent,
            payload_after,
            money_after.amount_base if money_after else None,
            ticket.attachments_count,
            ticket.rule_hits or [],
        )
        if hits != (ticket.rule_hits or []):
            values["rule_hits"] = hits

        if (
            ticket_type.code == OPERATION_TYPE_CODE
            and ticket.assigned_user_id is None
            and "assigned_user_id" not in values
            and body.get("assigned_user_id") is None
        ):
            captain = await self._named_crew(payload_after.get("captain"), ROLE_PILOT)
            if captain is not None:
                values["assigned_user_id"] = captain.id

        target: TicketTypeStatus | None = None
        if body.get("status_code") and body["status_code"] != before_status.code:
            if not correcting and not can_status(self.held, ticket_type.code):
                message = (
                    OPERATION_STATUS_MESSAGE
                    if ticket_type.code == OPERATION_TYPE_CODE
                    else NO_STATUS_MESSAGE
                )
                raise TicketError("forbidden", message)
            target = await self._plan_status(
                ticket,
                ticket_type,
                body["status_code"],
                hits,
                money_after,
                unrestricted=correcting,
                payload=payload_after,
            )
            values["status_id"] = target.id
            values["closed_at"] = datetime.now(timezone.utc) if target.is_final else None
        target = self._expiry_target(ticket_type, before_status, target, payload_after, changed)
        if target is not None:
            values["status_id"] = target.id
            values["closed_at"] = datetime.now(timezone.utc) if target.is_final else None

        updated = await super().update(ticket.id, values)
        if target is not None:
            await self.repository.record_status_change(updated, before_status.name, target.name)
        for followup in followups:
            await followup(updated)
        if body.get("comment"):
            await self.repository.add_comment(
                updated, self.principal.user_id, self.principal.full_name, body["comment"].strip()
            )
            await self.repository.record_comment(updated, body["comment"].strip())
        await self._record_new_hits(updated, new_hits)
        await self._hooks(TicketEvent.UPDATED, updated)
        if target is not None:
            await self._hooks(
                TicketEvent.STATUS_CHANGED, updated, previous_status=before_status.code
            )
        if ticket_type.code == OPERATION_TYPE_CODE:
            if updated.status.code == "cancelled":
                await self.airworthiness.cancel_children(updated)
                await self.airworthiness.sync_tail(updated.aircraft_code)
            else:
                await self.airworthiness.sync_operation(updated)
        elif ticket_type.code == "technical_report" and target is not None:
            if updated.status.code == "grounded":
                await self.airworthiness.ground_report(updated)
            else:
                await self.airworthiness.sync_tail(updated.aircraft_code)
        await self._link_flight(updated, ticket_type.code)
        if ticket_type.code == OPERATION_TYPE_CODE and body.get("payload") is not None:
            await self._register_fixed_expenses(updated)
        return updated

    async def _apply_payload(
        self,
        ticket: Ticket,
        ticket_type: TicketType,
        incoming: dict[str, Any],
        values: dict[str, Any],
        held: frozenset[str] | None = None,
        unrestricted: bool = False,
        changed: set[str] | None = None,
    ) -> tuple[dict[str, Any], Money | None]:
        """Validate and merge a payload change into `values`. Returns the new payload and
        the money it resolves to (the frozen one when amount and currency did not move)."""
        checked = await self._checked_payload(
            ticket_type,
            incoming,
            existing=dict(ticket.payload or {}),
            creating=False,
            held=(
                held
                if held is not None
                else fields_open_to(self.held, ticket_type.fields, unrestricted=unrestricted)
            ),
        )
        merged = checked.payload
        if ticket_type.code == OPERATION_TYPE_CODE:
            if (ticket.payload or {}).get(OFF_BASE_FUEL_ENTRIES) and merged.get(
                "off_base"
            ) is not True:
                raise TicketError(
                    "validation", "Hay abastecimientos fuera de base registrados.", "off_base"
                )
            if merged.get("off_base") is True and (
                OFF_BASE_FUEL_ENTRIES in incoming
                or (merged.get(OFF_BASE_FUEL_ENTRIES) and "off_base_fuel_liters" in checked.changed)
            ):
                total = fuel_receipt_total(merged, ticket.attachments)
                merged["off_base_fuel_liters"] = float(total)
                if total != to_decimal((ticket.payload or {}).get("off_base_fuel_liters")):
                    checked.changed.add("off_base_fuel_liters")
            if checked.changed & {"planned_fuel", "off_base"} and not any(
                d.step_code == "ground" and d.decision == "done" for d in ticket.decisions
            ):
                self._default_ground_fuel(merged, ticket.payload or {})
            if checked.changed & {"actual_departure", "actual_arrival"} and (
                merged.get("actual_departure") or merged.get("actual_arrival")
            ):
                if awaiting_departure(ticket):
                    await self.airworthiness.require_available(ticket.aircraft_code, merged)
                self._guard_preflight(ticket, merged)
            previous = ticket.payload or {}
            if (
                "preflight_findings" in checked.changed
                and previous.get("preflight_findings")
                and not merged.get("preflight_findings")
            ):
                reported = any(
                    d.step_code == "preflight" and d.decision == "done" for d in ticket.decisions
                )
                if reported and not clearance_granted(previous, ticket.decisions):
                    raise TicketError(
                        "validation",
                        "Las novedades registradas requieren el visto bueno de mantenimiento.",
                        "preflight_findings",
                    )
        if (
            ticket_type.code == "technical_report"
            and ticket.parent_id
            and checked.changed & {"actual_departure", "actual_arrival"}
            and (merged.get("actual_departure") or merged.get("actual_arrival"))
        ):
            parent = await self.repository.get_internal(ticket.parent_id)
            if parent is not None:
                if awaiting_departure(parent):
                    await self.airworthiness.require_available(
                        parent.aircraft_code, parent.payload or {}
                    )
                self._guard_preflight(
                    parent, linked_arrival=arrival_confirmed(ticket.payload or {})
                )
        if changed is not None:
            changed.update(checked.changed)
        if ticket_type.code == "expense" and "concept" in checked.changed:
            for attachment in ticket.attachments:
                concepts = OPERATION_RECEIPT_CONCEPTS.get(attachment.document_type)
                if concepts and merged.get("concept") not in concepts:
                    raise TicketError(
                        "validation",
                        "El comprobante asociado corresponde a otro concepto. Quítalo antes de cambiar el gasto.",
                        "concept",
                    )
        aircraft = ticket_type.field_by_role(FieldRole.AIRCRAFT.value)
        if aircraft and aircraft.key in checked.changed:
            if ticket_type.is_root and not unrestricted:
                raise TicketError(
                    "validation",
                    "La matrícula de una operación no se puede cambiar: anúlala y crea otra.",
                    field=aircraft.key,
                )
            registration = self._registration(ticket_type, merged)
            values["aircraft_code"] = registration
        parent = await self.repository.get_internal(ticket.parent_id) if ticket.parent_id else None
        self._guard_expense(ticket_type, merged, parent, checked.changed)
        # The rate stays frozen: editing a note must not revalue an old expense.
        money = await self._value_money(ticket_type, merged, parent, _money_of(ticket))
        if ticket_type.code == OPERATION_TYPE_CODE:
            await self._exclusive_people(ticket, merged)
            await self._guard_seats(ticket_type, merged)
            if {"service_type", "regime", "dangerous_goods"} & set(checked.changed):
                manifest = await TicketPassengerRepository(self.repository.session).manifest(
                    ticket.id
                )
                self._reject_service(merged, len(manifest))
        values["payload"] = merged
        values.update(_money_columns(money))
        await self._reject_double_booking(
            ticket_type,
            merged,
            values.get("aircraft_code", ticket.aircraft_code),
            ticket.id,
            check_availability=awaiting_departure(ticket)
            and (
                values.get("aircraft_code", ticket.aircraft_code) != ticket.aircraft_code
                or aircraft_spans(merged) != aircraft_spans(ticket.payload or {})
                or merged.get("date") != (ticket.payload or {}).get("date")
            ),
        )
        await self._reject_busy_passengers(ticket_type, merged, None, ticket.id)
        if ticket_type.code == OPERATION_TYPE_CODE:
            await self._reject_operation_documents(merged, ticket.id)
        date_field = ticket_type.field_by_role(FieldRole.ACCOUNTING_DATE.value)
        if date_field and date_field.key in checked.changed:
            created_day = ticket.created_at.astimezone(
                ZoneInfo(get_settings().BUSINESS_TIMEZONE)
            ).date()
            values["accounting_date"] = self._accounting_date(ticket_type, merged, created_day)
            await self._reject_if_date_in_closed_period(
                ticket_type,
                values["accounting_date"],
                ticket.code,
                "mover a un período cerrado",
            )
        return merged, money

    async def _reassign(
        self, ticket: Ticket, body: dict[str, Any], values: dict[str, Any], followups: list[Any]
    ) -> None:
        if "assigned_role_id" in body and body["assigned_role_id"] != ticket.assigned_role_id:
            await self._check_role(body["assigned_role_id"])
            before = ticket.assigned_role_name
            values["assigned_role_id"] = body["assigned_role_id"]
            new_id = body["assigned_role_id"]

            async def note_role(updated: Ticket, before=before, new_id=new_id) -> None:
                await self.repository.record_reassignment(
                    updated, "assigned_role", "Responsable", before, updated.assigned_role_name
                )

            followups.append(note_role)
        if "assigned_user_id" in body and body["assigned_user_id"] != ticket.assigned_user_id:
            await self._check_user(body["assigned_user_id"])
            before_user = ticket.assigned_user_name
            values["assigned_user_id"] = body["assigned_user_id"]

            async def note_user(updated: Ticket, before=before_user) -> None:
                await self.repository.record_reassignment(
                    updated,
                    "assigned_user",
                    "Responsable puntual",
                    before,
                    updated.assigned_user_name,
                )

            followups.append(note_user)

    @staticmethod
    def _require_base_fuel_receipt(ticket: Ticket, payload: dict[str, Any]) -> None:
        if payload.get("fuel_requested"):
            if not (payload.get("fuel_quantity") or 0) > 0:
                raise TicketError("validation", "Confirma los litros abastecidos.", "fuel_quantity")
            if not any(file.field_key == "fuel_slip_file" for file in ticket.attachments):
                raise TicketError(
                    "validation",
                    "Adjunta el comprobante de combustible de la base.",
                    "fuel_slip_file",
                )

    @staticmethod
    def _guard_preflight(
        ticket: Ticket, payload: dict[str, Any] | None = None, *, linked_arrival: bool = False
    ) -> None:
        if ticket.type.code != OPERATION_TYPE_CODE or not ticket.type.step_by_code("preflight"):
            return
        previous = ticket.payload or {}
        if preflight_required(previous, ticket.decisions, linked_arrival=linked_arrival):
            current = previous if payload is None else payload
            problem = preflight_problem(current, ticket.decisions)
            if problem:
                raise TicketError("validation", problem)
            TicketService._require_base_fuel_receipt(ticket, current)
            if current.get("off_base") is True:
                fuel_receipt_total(current, ticket.attachments)

    async def _require_flight_confirmation(
        self, ticket: Ticket, payload: dict[str, Any] | None = None
    ) -> None:
        data = ticket.payload if payload is None else payload
        arrival = arrival_confirmed(data)
        if ticket.type.code == OPERATION_TYPE_CODE:
            operation_id = ticket.id
            if awaiting_departure(ticket):
                await self.airworthiness.require_available(ticket.aircraft_code, data or {})
            linked_arrival = False
            if not arrival:
                reports = await self.repository.children_of(ticket.id, "technical_report")
                linked_arrival = any(arrival_confirmed(report.payload) for report in reports)
                arrival = linked_arrival
            self._guard_preflight(ticket, data, linked_arrival=linked_arrival)
        elif ticket.type.code == "technical_report" and ticket.parent_id:
            operation_id = ticket.parent_id
            parent = await self.repository.get_internal(operation_id)
            if parent:
                if awaiting_departure(parent):
                    await self.airworthiness.require_available(
                        parent.aircraft_code, parent.payload or {}
                    )
                self._guard_preflight(
                    parent, linked_arrival=arrival_confirmed(ticket.payload or {})
                )
            if not arrival:
                arrival = bool(parent and arrival_confirmed(parent.payload))
        else:
            return
        if not arrival:
            raise TicketError("validation", "Confirma la hora real de llegada.", ARRIVAL_KEY)
        if await self.repository.manifest_has_pending_confirmation(operation_id):
            raise TicketError(
                "validation",
                "Confirma quién viajó y quién no viajó en el manifiesto.",
                "passengers",
            )

    async def _plan_status(
        self,
        ticket: Ticket,
        ticket_type: TicketType,
        code: str,
        hits: list[dict[str, Any]],
        money: Money | None,
        unrestricted: bool = False,
        payload: dict[str, Any] | None = None,
    ) -> TicketTypeStatus:
        target = ticket_type.status_by_code(code)
        if target is None:
            raise TicketError("validation", "Ese estado no existe para este tipo.", "status_code")
        if ticket_type.code == OPERATION_TYPE_CODE:
            if code == FLIGHT_BLOCKED:
                raise TicketError(
                    "validation",
                    "El estado de bloqueo se actualiza al verificar la disponibilidad.",
                    "status_code",
                )
            if awaiting_departure(ticket) and code != "cancelled":
                await self.airworthiness.require_available(
                    ticket.aircraft_code, payload or ticket.payload or {}
                )
                if (payload or ticket.payload or {}).get(
                    "preflight_findings"
                ) and not clearance_granted(payload or ticket.payload or {}, ticket.decisions):
                    raise TicketError(
                        "validation",
                        "Vuelo bloqueado: falta el visto bueno de mantenimiento.",
                        "status_code",
                    )
        report_payload = payload if payload is not None else ticket.payload or {}
        if ticket_type.code == "technical_report" and report_requires_airworthiness(
            ticket, report_payload
        ):
            if code not in {"grounded", "cancelled", "solved"}:
                raise TicketError(
                    "validation",
                    "La aeronave sigue detenida hasta confirmar su aeronavegabilidad.",
                    "status_code",
                )
            if code == "solved" and not report_release_confirmed(ticket, report_payload):
                raise TicketError(
                    "validation",
                    "Registra la verificación y una evaluación aeronavegable antes de resolver el reporte.",
                    "status_code",
                )
        allowed = ticket.status.next_codes
        # A correction may leave the drawn path. Closing a counted status still
        # runs the circuit: the permission does not skip signatures or the seal.
        if not unrestricted and allowed is not None and target.code not in allowed:
            raise TicketError(
                "validation",
                f"No se puede pasar de «{ticket.status.name}» a «{target.name}».",
                "status_code",
            )
        if target.is_final:
            if ticket_type.code == "expense":
                verifier = ticket_type.step_by_code("verify")
                if verifier is not None and not _may_record_step(verifier, self.principal):
                    raise TicketError("forbidden", "Administración verifica o rechaza los gastos.")
            if ticket_type.code == OPERATION_TYPE_CODE and target.counts_as_committed:
                flight_payload = payload if payload is not None else ticket.payload
                if (flight_payload or {}).get("off_base") is True:
                    fuel_receipt_total(flight_payload, ticket.attachments)
            await self._check_closing(ticket, ticket_type, target, hits, money, payload=payload)
            if (
                target.counts_as_committed
                and ticket_type.code in {"technical_report", OPERATION_TYPE_CODE}
            ) or (ticket_type.code == "technical_report" and target.code == "no_findings"):
                await self._require_flight_confirmation(ticket, payload)
        return target

    async def _check_closing(
        self,
        ticket: Ticket,
        ticket_type: TicketType,
        target: TicketTypeStatus,
        hits: list[dict[str, Any]],
        money: Money | None,
        *,
        payload: dict[str, Any] | None = None,
    ) -> None:
        """What must hold before a ticket reaches a final state that counts.

        Rejecting or cancelling is always possible: demanding the whole circuit to refuse
        something would force people to fabricate approvals.
        """
        if not target.counts_as_committed:
            return
        if ticket_type.code == OPERATION_TYPE_CODE and PERM_OPERATION_SEAL not in self.held:
            raise TicketError("forbidden", SEAL_MESSAGE)
        if ticket_type.is_root:
            blockers = await self.repository.unresolved_blockers(ticket.id)
            if blockers:
                await self._hooks(TicketEvent.CLOSE_BLOCKED, ticket, blockers=blockers)
                codes = ", ".join(b.code for b in blockers)
                raise TicketError(
                    "validation", f"No se puede cerrar: {codes} sigue(n) sin resolver."
                )
        if missing_authorization(hits, ticket.authorization, money.amount_base if money else None):
            raise TicketError(
                "validation",
                "Una regla exige la autorización de la dirección antes de dar por bueno este gasto.",
            )
        done = {d.step_code for d in ticket.decisions}
        # Signing steps answer in `closing_check`, which names the roles that still owe one.
        pending = [
            s.name
            for s in ticket_type.steps
            if s.required and not s.requires_signature and s.code not in done
        ]
        if pending:
            raise TicketError("validation", f"Faltan pasos por registrar: {', '.join(pending)}.")
        if ticket_type.code == "expense" and any(
            reading.status == ExtractionStatus.EXTRACTED.value
            for reading in await self.extractions.for_ticket(ticket.id)
        ):
            raise TicketError(
                "validation", "Valida la lectura de los comprobantes antes de verificar el gasto."
            )
        if await self.extractions.has_pending_doubt(ticket.id):
            raise TicketError(
                "validation",
                "Hay lecturas de comprobantes con datos de baja confianza sin validar.",
            )
        if ticket_type.code == "expense":
            expense = ticket.payload if payload is None else payload
            self._require_expense_payment(ticket, expense or {})
        context = TicketContext(
            self, ticket, ticket_type, TicketEvent.STATUS_CHANGED, {"target_status": target}
        )
        for check in CLOSE_CHECKS:
            message = await check(context)
            if message:
                raise TicketError("validation", message)

    @staticmethod
    def _require_expense_payment(ticket: Ticket, payload: dict[str, Any]) -> None:
        """Expenses paid outside the company need the means and evidence of disbursement."""
        requires_receipt = expense_requires_receipt(payload)
        if requires_receipt and not ticket.attachments_count:
            raise TicketError(
                "validation", "Adjunta o vincula el comprobante antes de verificar el gasto."
            )
        method = payload.get("payment_method")
        has_payment_proof = any(file.field_key == "payment_proof" for file in ticket.attachments)
        if not isinstance(method, str) or method not in EXPENSE_PAYMENT_PROOF:
            if payload.get("concept") != "towing" or method or has_payment_proof:
                raise TicketError(
                    "validation",
                    "Selecciona el medio de pago antes de verificar el gasto.",
                    "payment_method",
                )
            return
        if not has_payment_proof:
            raise TicketError("validation", EXPENSE_PAYMENT_PROOF[method], "payment_proof")

    # ------------------------------------------------------------------ decisions

    async def decide(self, id, data) -> Ticket:  # noqa: A002
        await self.airworthiness.lock()
        body = data.model_dump() if hasattr(data, "model_dump") else dict(data)
        ticket = await self._scoped(id, lock=True)
        ticket_type = ticket.type
        step = ticket_type.step_by_code(body["step_code"])
        if step is None:
            if PERM_DECIDE_ANY not in self.held:
                self._require_edit(ticket_type)
            raise TicketError("validation", "Ese paso no existe para este tipo.", "step_code")
        principal = self.principal
        # A signing step belongs to its role alone: signing is personal, so it needs neither
        # edit rights on the type nor the "decide any" bypass (the step's role is enough).
        await self._reject_if_locked(ticket, "registrar una decisión en")
        if self._is_expired(ticket):
            raise TicketError("locked", EXPIRED_MESSAGE)
        if step.requires_signature:
            if step.role_id != principal.role_id:
                raise TicketError(
                    "forbidden", "Esa firma le corresponde a otro rol; no puedes registrarla."
                )
        elif not _may_record_step(step, principal):
            raise TicketError(
                "forbidden", "Ese paso le corresponde a otro rol; no puedes registrarlo."
            )
        elif PERM_DECIDE_ANY not in principal.permissions:
            self._require_edit(ticket_type)
        done = str(body["decision"]) == DecisionValue.DONE.value
        if ticket_type.code == OPERATION_TYPE_CODE and done:
            payload = ticket.payload or {}
            if awaiting_departure(ticket) and step.code in {"planning", "requirements"}:
                await self.airworthiness.require_available(ticket.aircraft_code, payload)
            findings = payload.get("preflight_findings") or []
            preflight = next((d for d in ticket.decisions if d.step_code == "preflight"), None)
            observation = findings_summary(payload)
            if step.code == "preflight":
                if ticket_type.step_by_code("planning") and not any(
                    d.step_code == "planning" and d.decision == "done" for d in ticket.decisions
                ):
                    raise TicketError(
                        "validation", "Registra primero la planificación de la tripulación."
                    )
                if base_fuel_pending(payload, ticket.decisions):
                    raise TicketError(
                        "validation",
                        "Registra primero el abastecimiento de combustible de apoyo en tierra.",
                    )
                if payload.get("crew_inspection") is not True:
                    raise TicketError(
                        "validation", "Confirma la inspección de la tripulación.", "crew_inspection"
                    )
                if findings and not str(payload.get("preflight_detail") or "").strip():
                    raise TicketError(
                        "validation", "Describe las novedades de prevuelo.", "preflight_detail"
                    )
                body = {**body, "observation": observation}
            if step.code == "preflight_clearance":
                if (
                    not findings
                    or not preflight
                    or preflight.decision != "done"
                    or preflight.observation != observation
                ):
                    raise TicketError(
                        "validation", "Espera el reporte de prevuelo de la tripulación."
                    )
                if (
                    payload.get("preflight_airworthy") is not True
                    or not str(payload.get("preflight_maintenance_note") or "").strip()
                ):
                    raise TicketError(
                        "validation", "Registra la evaluación y el visto bueno de mantenimiento."
                    )
                body = {**body, "observation": observation}
            if step.code == "requirements" and findings:
                if not clearance_granted(payload, ticket.decisions):
                    raise TicketError(
                        "validation",
                        "Vuelo bloqueado: falta el visto bueno de mantenimiento para las novedades de prevuelo.",
                    )
        if done and (
            (ticket_type.code == OPERATION_TYPE_CODE and step.code == "requirements")
            or (ticket_type.code == "technical_report" and step.code == "report")
        ):
            await self._require_flight_confirmation(ticket)
            if (
                ticket_type.code == "technical_report"
                and (ticket.payload or {}).get("has_finding") is True
            ):
                description = (
                    str((ticket.payload or {}).get("description") or "").strip().casefold()
                )
                if (
                    not description
                    or description == "pendiente del piloto"
                    or description.startswith("sin novedad")
                ):
                    raise TicketError(
                        "validation", "Describe la novedad que presentó la aeronave.", "description"
                    )
        if (
            ticket_type.code == OPERATION_TYPE_CODE
            and step.code == "preflight_clearance"
            and not done
        ):
            payload = ticket.payload or {}
            preflight = next((d for d in ticket.decisions if d.step_code == "preflight"), None)
            if (
                not payload.get("preflight_findings")
                or not preflight
                or preflight.decision != "done"
                or preflight.observation != findings_summary(payload)
            ):
                raise TicketError("validation", "Espera el reporte de prevuelo de la tripulación.")
            if not str(payload.get("preflight_maintenance_note") or "").strip():
                raise TicketError(
                    "validation",
                    "Registra la evaluación de mantenimiento.",
                    "preflight_maintenance_note",
                )
            body = {**body, "observation": findings_summary(payload)}
        if ticket_type.code == "technical_report" and step.code == "airworthiness":
            body = {**body, "observation": airworthiness_observation(ticket.payload or {})}
        if (
            done
            and ticket_type.code == "technical_report"
            and ticket.parent_id
            and step.code == "diagnosis"
        ):
            recorded = any(
                d.step_code == "report" and d.decision == "done" for d in ticket.decisions
            )
            if not recorded or (ticket.payload or {}).get("has_finding") is not True:
                raise TicketError(
                    "validation",
                    "Espera el reporte de novedad de la tripulación antes de registrar el diagnóstico.",
                )
        if done and ticket_type.code == OPERATION_TYPE_CODE and step.code == "technical":
            reports = await self.repository.children_of(ticket.id, type_code="technical_report")
            if any(
                (report.payload or {}).get("has_finding") is True and not report.status.is_final
                for report in reports
            ):
                raise TicketError(
                    "validation", "Resuelve el reporte de novedad antes de registrar mantenimiento."
                )
        if done and ticket_type.code == OPERATION_TYPE_CODE:
            data = ticket.payload or {}
            if step.code in {"ground", "preflight"}:
                self._require_base_fuel_receipt(ticket, data)
            if step.code in {"preflight", "requirements"} and data.get("off_base") is True:
                fuel_receipt_total(data, ticket.attachments)
        if (
            ticket_type.code == OPERATION_TYPE_CODE
            and step.code == "administration"
            and str(body["decision"]) == DecisionValue.DONE.value
        ):
            children = await self.repository.children_of(ticket.id)
            members = [ticket, *children]
            counts = await self.supports.counts(member.id for member in members)
            inventory = await self.supports.inventory(members)
            found = closing_blockers(
                ticket,
                children,
                counts,
                [
                    (item.ticket_id, item.ticket_code, item.name)
                    for item in inventory
                    if item.awaiting_validation
                ],
            )
            expense_ids = {child.id for child in children if child.type.code == "expense"}
            pending = [
                block
                for block in found
                if block.kind == BlockerKind.UNRESOLVED_CHILD and block.ticket_id in expense_ids
            ]
            if pending:
                raise TicketError(
                    "validation",
                    "Verifica o rechaza los gastos pendientes: "
                    + ", ".join(block.ticket_code for block in pending),
                )
            message = hard_block_message(
                found,
                frozenset(
                    {BlockerKind.PENDING_STEP, BlockerKind.UNRESOLVED_CHILD, BlockerKind.SIGNATURE}
                ),
            )
            if message:
                raise TicketError("validation", message)
        # Only a fulfilled signing step carries the decider's own signature image.
        # The profile stores a Blackbox pointer; the decision freezes the bytes read now.
        signature = None
        if str(body["decision"]) == DecisionValue.DONE.value and step.requires_signature:
            stored = await self.users.get_signature(principal.user_id)
            try:
                signature = await read_for_seal(principal.user_id, stored)
            except SignatureArchiveError:
                raise TicketError("storage", STORAGE_DOWN) from None
        previous, current = await self.repository.upsert_decision(
            ticket,
            step.code,
            step.name,
            str(body["decision"]),
            body.get("observation"),
            principal.user_id,
            principal.full_name,
            signature or None,
        )
        await self.repository.record_decision(ticket, step.name, previous, current)
        if ticket_type.code == OPERATION_TYPE_CODE:
            await self.airworthiness.sync_operation(ticket)
        await self._sync_progress_status(ticket, ticket_type)
        await self._advance_after_decision(ticket, ticket_type)
        if ticket_type.code == "technical_report":
            if ticket.status.code == "grounded":
                await self.airworthiness.ground_report(ticket)
            else:
                await self.airworthiness.sync_tail(ticket.aircraft_code)
        await self._hooks(
            TicketEvent.DECISION, ticket, step_code=step.code, decision=str(body["decision"])
        )
        return ticket

    async def _sync_progress_status(self, ticket: Ticket, ticket_type: TicketType) -> None:
        """Move the ticket when one of its statuses has an advance rule.

        A type without rules is unchanged here. The generic first-decision
        advance still runs afterwards for a ticket that stayed in its initial status.
        """
        if ticket.status.is_final or ticket.status.code == FLIGHT_BLOCKED:
            return
        code = status_for_rules(
            [
                {
                    "code": status.code,
                    "sort_order": status.sort_order,
                    "is_initial": status.is_initial,
                    "is_final": status.is_final,
                    "advance_rules": status.advance_rules,
                }
                for status in ticket_type.statuses
            ],
            ticket.payload,
            [d.step_code for d in ticket.decisions],
            [s.code for s in ticket_type.steps if s.required and not s.requires_signature],
            ticket.status.code,
        )
        report_payload = ticket.payload or {}
        if ticket_type.code == "technical_report" and report_requires_airworthiness(
            ticket, report_payload
        ):
            if (
                ticket.status.code == "grounded"
                or code in {"grounded", "solved"}
                or report_payload.get("airworthiness_condition") == "not_airworthy"
            ):
                code = "solved" if report_release_confirmed(ticket, report_payload) else "grounded"
        if ticket_type.code == "expense":
            verification = next((d for d in ticket.decisions if d.step_code == "verify"), None)
            if verification and verification.decision in (
                DecisionValue.DONE.value,
                DecisionValue.REJECTED.value,
            ):
                code = (
                    "verified" if verification.decision == DecisionValue.DONE.value else "rejected"
                )
        if code is None or code == ticket.status.code:
            return
        target = ticket_type.status_by_code(code)
        if target is None:
            return
        if target.is_final and target.counts_as_committed:
            await self._check_closing(
                ticket, ticket_type, target, ticket.rule_hits or [], _money_of(ticket)
            )
        before_name, before_code = ticket.status.name, ticket.status.code
        await self.repository.touch(
            ticket,
            status_id=target.id,
            closed_at=datetime.now(timezone.utc) if target.is_final else None,
        )
        await self.repository.record_status_change(ticket, before_name, target.name)
        await self._hooks(TicketEvent.STATUS_CHANGED, ticket, previous_status=before_code)

    async def _advance_after_decision(self, ticket: Ticket, ticket_type: TicketType) -> None:
        """The first decision moves a ticket out of its initial status into the first
        in-progress one, so nobody has to remember to do it by hand.

        A type that stores advance rules moves only through those rules. The generic
        jump would ignore them (planning an operation would mark it in progress).
        """
        if any(status.advance_rules for status in ticket_type.statuses):
            return
        if not ticket.status.is_initial:
            return
        progress = next(
            (s for s in ticket_type.statuses if not s.is_initial and not s.is_final), None
        )
        if progress is None:
            return
        allowed = ticket.status.next_codes
        if allowed is not None and progress.code not in allowed:
            return
        before = ticket.status.name
        await self.repository.touch(ticket, status_id=progress.id)
        await self.repository.record_status_change(ticket, before, progress.name)

    # ------------------------------------------------------------------ authorization

    async def authorize(self, id, data) -> Ticket:  # noqa: A002
        """Management approval of an expense a rule flagged, tied to the amount approved."""
        note = (data.model_dump() if hasattr(data, "model_dump") else dict(data)).get("note")
        ticket = await self._scoped(id, lock=True)
        await self._reject_if_locked(ticket, "autorizar")
        if not any(
            h.get("action") == RuleAction.REQUIRE_AUTHORIZATION for h in ticket.rule_hits or []
        ):
            raise TicketError("validation", "Este registro no necesita autorización.")
        actor = self.principal
        approved = ticket.amount_base or Decimal(0)
        stamp = {
            "by": actor.full_name,
            "by_id": str(actor.user_id),
            "role": actor.role_name,
            "at": datetime.now(timezone.utc).isoformat(),
            "note": note,
            "amount_base": float(approved),
        }
        await self.repository.touch(ticket, authorization=stamp)
        await self.repository.record_authorization(
            ticket,
            actor.full_name,
            f"autorizó {ticket.code} ({approved} {ticket.base_currency or ''})".rstrip(),
        )
        await self._hooks(TicketEvent.AUTHORIZED, ticket)
        return ticket

    # ------------------------------------------------------------------ attachments support
    # Public entry points of the attachments module (it owns the files, not the ticket rules).

    async def visible_ticket(self, id) -> Ticket:  # noqa: A002
        """A ticket the caller may view; anything else is a 404."""
        return await self._scoped(id)

    async def open_for_change(self, id, attempt: str, fresh: bool = False) -> Ticket:  # noqa: A002
        """Lock a ticket for a change by someone who may edit its type. A closed one is
        refused (409) and the attempt is audited as `denied`. `fresh` re-reads the row (a
        second lock on the same request after a commit)."""
        ticket = await self._scoped(id, lock=True, fresh=fresh)
        if PERM_DECIDE_ANY not in self.held:
            self._require_edit(ticket.type)
        await self._reject_if_locked(ticket, attempt)
        return ticket

    async def open_for_share(self, id, attempt: str, fresh: bool = False) -> Ticket:  # noqa: A002
        """Lock a ticket so anyone who can see it may attach a file. A closed one is refused."""
        ticket = await self._scoped(id, lock=True, fresh=fresh)
        await self._reject_if_locked(ticket, attempt)
        return ticket

    def may_edit_type(self, ticket_type: TicketType) -> bool:
        return can_edit(self.held, ticket_type.code) or can_create(self.held, ticket_type.code)

    async def _permit_file_counts(self, ticket_id: UUID) -> tuple[int, int, bool]:
        """`(animal permits, INAC attachments, whether a child INAC permit exists)`."""
        by_field = await self.repository.files_by_field([ticket_id])
        children = await self.repository.children_of(ticket_id, INAC_CHILD_TYPE)
        inac = by_field.get(INAC_ATTACHMENT_FIELD, 0)
        if children:
            child_files = await self.repository.files_by_field([child.id for child in children])
            inac += child_files.get(INAC_CHILD_FIELD, 0)
        return by_field.get(ANIMAL_PERMIT_FIELD, 0), inac, bool(children)

    async def _reject_operation_documents(
        self, payload: dict[str, Any], ticket_id: UUID | None
    ) -> None:
        animal = inac = 0
        child = False
        if ticket_id is not None:
            animal, inac, child = await self._permit_file_counts(ticket_id)
        problem = document_problem(payload, animal_files=animal, inac_files=inac, child_inac=child)
        if problem:
            raise TicketError("validation", problem[1], field=problem[0])

    async def reevaluate_rules(self, ticket: Ticket) -> None:
        """Re-run the rules after something they read changed (the attachment count)."""
        if ticket.type.code == OPERATION_TYPE_CODE:
            await self._reject_operation_documents(dict(ticket.payload or {}), ticket.id)
        parent = await self.repository.get_internal(ticket.parent_id) if ticket.parent_id else None
        hits, new_hits = await self._rule_state(
            ticket.type,
            ticket.id,
            parent,
            dict(ticket.payload or {}),
            ticket.amount_base,
            ticket.attachments_count,
            ticket.rule_hits or [],
        )
        changed = {"rule_hits": hits} if hits != (ticket.rule_hits or []) else {}
        await self.repository.touch(ticket, **changed)
        await self._record_new_hits(ticket, new_hits)

    async def fire(self, event: TicketEvent, ticket: Ticket, **extra: Any) -> None:
        """Run the hooks of an event raised by another module (attachments)."""
        await self._hooks(event, ticket, **extra)

    async def reading_hints(self, ticket_type: TicketType) -> ReadHints | None:
        """What a reader may propose for this type; None when the type records no amount."""
        amount = ticket_type.field_by_role(FieldRole.AMOUNT.value)
        if amount is None:
            return None
        by_role = {role: ticket_type.field_by_role(role.value) for role in FieldRole}
        item = by_role[FieldRole.ITEM]
        concepts = (
            sorted(await self.catalog.active_codes(item.catalog)) if item and item.catalog else []
        )
        if item and not item.catalog:
            concepts = sorted(option_values(item.options))

        def key_of(role: FieldRole, default: str) -> str:
            found = by_role[role]
            return found.key if found else default

        return ReadHints(
            currencies=tuple(sorted(await self.catalog.active_codes(CURRENCY_CATALOG))),
            concept_codes=tuple(concepts),
            amount_key=amount.key,
            currency_key=key_of(FieldRole.CURRENCY, "currency"),
            item_key=key_of(FieldRole.ITEM, "item"),
            accounting_date_key=key_of(FieldRole.ACCOUNTING_DATE, "accounting_date"),
            supplier_key=key_of(FieldRole.SUPPLIER, "supplier"),
        )

    async def checked_reading(
        self, ticket_type: TicketType, proposed: list[tuple[str, Any, str]]
    ) -> list[dict[str, Any]]:
        """Run machine-proposed values through the same validation as a form: what the type
        would reject is dropped (never guessed), the rest is normalized. A supplier the catalog
        does not have travels as `unlisted`, so the person sees the name that was read."""
        definitions = {f.key for f in ticket_type.fields}
        everything = frozenset(f.edit_permission for f in ticket_type.fields if f.edit_permission)
        supplier = ticket_type.field_by_role(FieldRole.SUPPLIER.value)
        kept: list[dict[str, Any]] = []
        for key, value, confidence in proposed:
            if key not in definitions or value is None:
                continue
            if supplier is not None and key == supplier.key and supplier.catalog:
                code = match_supplier(str(value), await self.catalog.active_names(supplier.catalog))
                if code is None:
                    kept.append({"key": key, "value": str(value), "confidence": UNLISTED})
                    continue
                value = code
            catalogs = await self._catalogs_for(ticket_type, [key])
            owners = await self._fbo_service_owners(ticket_type, {key: value})
            result = validate_payload(
                ticket_type.fields,
                {key: value},
                existing=None,
                creating=False,
                held=everything,
                catalogs=catalogs,
                service_owners=owners,
            )
            if result.errors or result.forbidden or key not in result.payload:
                continue
            kept.append({"key": key, "value": result.payload[key], "confidence": confidence})
        return kept

    # ------------------------------------------------------------------ history

    async def history(self, id, page: int, count: int):  # noqa: A002
        ticket = await self._scoped(id)
        events, total = await self.events.list_paginated(
            page=page,
            count=count,
            filters={"entity": "ticket", "entity_id": str(ticket.id)},
        )
        principal = self.principal
        if (
            principal.role_code not in {"ground", "maintenance", "pilot", "copilot", "avsec"}
            or principal.sees_full_ticket
            or PERM_DECIDE_ANY in principal.permissions
            or ticket.type.code
            not in {OPERATION_TYPE_CODE, "technical_report", "expense", "inac_permit"}
        ):
            return events, total
        keys = {field.key: None for field in ticket.type.fields}
        visible = visible_payload(
            keys,
            ticket.type.fields,
            self.held,
            sees_full=False,
            own_steps={
                step.code
                for step in ticket.type.steps
                if step.role_id == principal.role_id
                or shares_operational_step(
                    principal.role_code, step.role_code, signature=step.requires_signature
                )
            },
            role_code=principal.role_code,
            type_code=ticket.type.code,
        )
        hidden = keys.keys() - visible.keys()
        hidden.add("payload")
        if principal.role_code in {"ground", "maintenance", "avsec"}:
            hidden |= {
                "title",
                "client_id",
                "client_name",
                "client_code",
                "amount",
                "amount_base",
                "currency",
            }
            hidden |= CREW_ROUTE_KEYS | {
                "alternate",
                "scope",
                "relations",
                "schedule",
                "route_note",
                "actual_departure",
                "actual_arrival",
                "arrival_next_day",
                "exclusive_hold",
                "operated_minutes",
                "actt",
            }
        # Filter the response only; audit records remain immutable.
        return [
            AuditEventRead.model_validate(event).model_copy(
                update={
                    "changes": [
                        change
                        for change in event.changes
                        if change.get("field") not in hidden
                        and (
                            change.get("field") in visible
                            or event.actor_role == principal.role_name
                            or change.get("field") in {"status", "status_code", "status_id"}
                        )
                    ],
                    **(
                        {"summary": "Actualización del expediente", "entity_label": ticket.code}
                        if event.actor_role != principal.role_name
                        else {}
                    ),
                }
            )
            for event in events
        ], total

    # ------------------------------------------------------------------ readings

    async def list_readings(self, id) -> list[TicketExtraction]:  # noqa: A002
        ticket = await self._scoped(id)
        if self.principal.role_code == "maintenance" and not self.principal.sees_full_ticket:
            return []
        readings = await self.extractions.for_ticket(ticket.id)
        principal = self.principal
        visible_files = {
            file.id
            for file in ticket.attachments
            if can_view_attachment(
                file,
                principal.permissions,
                role_code=principal.role_code,
                type_code=ticket.type.code,
                sees_full=principal.sees_full_ticket,
            )
        }
        readings = [
            reading
            for reading in readings
            if reading.attachment_id is None or reading.attachment_id in visible_files
        ]
        return readings

    async def propose_reading(self, id, data) -> TicketExtraction:  # noqa: A002
        ticket = await self._scoped(id, lock=True)
        self._require_edit(ticket.type)
        await self._reject_if_locked(ticket, "registrar una lectura en")
        body = data.model_dump(mode="json") if hasattr(data, "model_dump") else dict(data)
        return await self.register_reading(
            ticket, body["fields"], ExtractionSource.MANUAL, self.principal.user_id
        )

    async def register_reading(
        self,
        ticket: Ticket,
        fields: list[dict[str, Any]],
        source: ExtractionSource,
        created_by: UUID | None = None,
        attachment_id: UUID | None = None,
        status: ExtractionStatus = ExtractionStatus.EXTRACTED,
    ) -> TicketExtraction:
        """Store a reading as a proposal. Public: the attachments/OCR module calls it."""
        definitions = {f.key: f for f in ticket.type.fields}
        stored: list[dict[str, Any]] = []
        for item in fields:
            definition = definitions.get(item["key"])
            if definition is None or definition.type == "file" or definition.read_only:
                raise TicketError(
                    "validation", "La lectura trae un campo que no existe.", item["key"]
                )
            stored.append(
                {
                    "key": item["key"],
                    "label": definition.label,
                    "value": item["value"],
                    "confidence": str(item.get("confidence", "high")),
                }
            )
        if len({s["key"] for s in stored}) != len(stored):
            raise TicketError("validation", "La lectura repite un campo.", "fields")
        reading = await self.extractions.create(
            {
                "ticket_id": ticket.id,
                "attachment_id": attachment_id,
                "source": source.value,
                "status": status.value,
                "fields": stored,
                "corrections": [],
                "created_by_id": created_by,
            }
        )
        await self.repository.record_reading(ticket, len(stored), source.value)
        return reading

    async def validate_reading(self, id, reading_id, data) -> Ticket:  # noqa: A002
        """A person approves what the machine read. The review gate is enforced here."""
        body = data.model_dump(mode="json") if hasattr(data, "model_dump") else dict(data)
        ticket = await self._scoped(id, lock=True)
        ticket_type = ticket.type
        if "review.validate" not in self.principal.permissions:
            raise TicketError("forbidden", "No tienes permiso para validar comprobantes.")
        self._require_edit(ticket_type)
        await self._reject_if_locked(ticket, "validar un comprobante de")
        reading = await self.extractions.get_of_ticket(ticket.id, reading_id)
        if reading is None:
            raise NotFoundException("lectura no encontrada")
        if reading.attachment_id is not None:
            principal = self.principal
            if not any(
                file.id == reading.attachment_id
                and can_view_attachment(
                    file,
                    principal.permissions,
                    role_code=principal.role_code,
                    type_code=ticket_type.code,
                    sees_full=principal.sees_full_ticket,
                )
                for file in ticket.attachments
            ):
                raise NotFoundException("lectura no encontrada")
        if reading.status != ExtractionStatus.EXTRACTED.value:
            raise TicketError("validation", "Esa lectura no está pendiente de validación.")

        proposal = reading.fields
        known = {f["key"] for f in proposal}
        approved = {a["key"]: a["value"] for a in body.get("fields") or []}
        unknown = sorted((set(approved) | set(body.get("confirmed") or [])) - known)
        if unknown:
            raise TicketError(
                "validation",
                "La validación nombra campos que la lectura no tiene.",
                errors={k: "Campo ajeno a la lectura" for k in unknown},
            )
        pending = unreviewed_fields(proposal, approved, body.get("confirmed") or [])
        if pending:
            names = ", ".join(f["label"] for f in pending)
            raise TicketError(
                "validation",
                f"Revisa antes de aprobar: {names} (confianza baja).",
                errors={f["key"]: "Revisa este dato antes de aprobar" for f in pending},
            )

        # A name the catalog lacks is evidence, not data: only the code the person chose is saved.
        final = {
            f["key"]: approved.get(f["key"], f["value"])
            for f in proposal
            if f.get("confidence") != UNLISTED
            or str(approved.get(f["key"], f["value"])) != str(f["value"])
        }
        values: dict[str, Any] = {}
        payload_after, money_after = await self._apply_payload(ticket, ticket_type, final, values)
        parent = await self.repository.get_internal(ticket.parent_id) if ticket.parent_id else None
        hits, new_hits = await self._rule_state(
            ticket_type,
            ticket.id,
            parent,
            payload_after,
            money_after.amount_base if money_after else None,
            ticket.attachments_count,
            ticket.rule_hits or [],
        )
        if hits != (ticket.rule_hits or []):
            values["rule_hits"] = hits
        changes = reading_corrections(proposal, approved)
        updated_fields = [{**f, "value": final.get(f["key"], f["value"])} for f in proposal]
        await self.extractions.mark_validated(
            reading, updated_fields, changes, self.principal.full_name
        )
        updated = await super().update(ticket.id, values)
        await self.repository.record_validation(updated, changes, ticket_type.field_labels())
        await self._record_new_hits(updated, new_hits)
        await self._hooks(TicketEvent.READING_VALIDATED, updated, reading_id=str(reading.id))
        return updated
