"""Aircraft readiness is shared by the fleet, calendar and flight workflow."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from app.config.notifications import NotificationKind, ROLE_EXECUTIVE, ROLE_PILOT, ROLE_COPILOT
from app.config.tickets import OPERATION_TYPE_CODE, OPERATION_PLANNED, OPERATION_EXPIRED
from app.exceptions.tickets import TicketError
from app.utils.dates import business_zone
from app.utils.actt import arrival_confirmed
from app.utils.operation_rules import caracas_today, past_operation_date
from app.utils.preflight import clearance_granted
from app.utils.reservation import aircraft_spans, overlaps

FLIGHT_BLOCKED = "flight_blocked"
BLOCKING_CONDITIONS = {"grounded": "fuera de servicio", "maintenance": "en mantenimiento"}
AIRCRAFT_MANAGE = "catalogs.aircrafts.manage"


def sheet_data(extra):
    try:
        data = json.loads(extra or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def awaiting_departure(ticket):
    if ticket.type.code != OPERATION_TYPE_CODE or ticket.status.is_final:
        return False
    if any(d.step_code == "requirements" and d.decision == "done" for d in ticket.decisions):
        return False
    if ticket.status.code in {OPERATION_PLANNED, FLIGHT_BLOCKED, OPERATION_EXPIRED}:
        return True
    payload = ticket.payload or {}
    # Before the preflight workflow, recorded arrival was enough to establish a flown operation.
    return isinstance(payload.get("preflight_findings"), list) or not arrival_confirmed(payload)


def report_requires_airworthiness(ticket, payload):
    return (
        ticket.status.code == "grounded"
        or payload.get("requires_workshop") is True
        or payload.get("aircraft_status") == "grounded"
        or payload.get("airworthiness_condition") == "not_airworthy"
    )


def airworthiness_observation(payload):
    return f"Condición de aeronavegabilidad: {payload.get('airworthiness_condition') or ''}"


def report_release_confirmed(ticket, payload):
    if payload.get("airworthiness_condition") != "airworthy":
        return False
    decisions = {d.step_code: d for d in ticket.decisions if d.decision == "done"}
    approval = decisions.get("airworthiness")
    if approval is None or approval.observation != airworthiness_observation(payload):
        return False
    required = [
        step.code for step in ticket.type.steps if step.required and not step.requires_signature
    ]
    return all(
        code in decisions and decisions[code].decided_at <= approval.decided_at for code in required
    )


class AirworthinessService:
    def __init__(self, repository, notifications=None):
        self.repository = repository
        self.notifications = notifications

    async def lock(self):
        await self.repository.lock()

    async def global_reason(self, tail):
        aircraft = await self.repository.fleet_item("aircrafts", tail)
        if aircraft is None or not aircraft.is_active:
            return "matrícula inactiva"
        report = await self.repository.grounded_report(tail)
        if report is not None:
            return f"reporte técnico {report.code}: aeronave detenida"
        sheet = await self.repository.fleet_item("aircraft_sheets", tail)
        if sheet is not None:
            if not sheet.is_active:
                return "ficha inactiva"
            return BLOCKING_CONDITIONS.get(sheet_data(sheet.extra).get("status"))
        return None

    async def calendar_windows(self, tail):
        zone = business_zone()
        found = []
        for event in await self.repository.blocks(tail):
            start = event.starts_at.astimezone(zone).replace(tzinfo=None)
            end_at = event.ends_at or (event.starts_at + timedelta(days=1))
            end = end_at.astimezone(zone).replace(tzinfo=None)
            if end <= start:
                end = start + timedelta(minutes=1)
            found.append((start, end, (event.title or "mantenimiento").strip() or "mantenimiento"))
        return found

    async def reason(self, tail, payload):
        if not tail:
            return None
        tail = tail.strip().upper()
        reason = await self.global_reason(tail)
        if reason:
            return reason
        spans = aircraft_spans(payload)
        # Requests without a departure time occupy an unspecified time on that day.
        if not spans and payload.get("date"):
            try:
                start = datetime.fromisoformat(payload["date"])
                spans = [(start, start + timedelta(days=1))]
            except (TypeError, ValueError):
                pass
        for start, end, title in await self.calendar_windows(tail):
            if any(overlaps(span, (start, end)) for span in spans):
                return title
        return None

    async def require_available(self, tail, payload):
        reason = await self.reason(tail, payload)
        if reason:
            raise TicketError(
                "validation",
                f"{tail} está indisponible por {reason}. No se puede autorizar el vuelo.",
                "aircraft",
            )

    async def sync_operation(self, ticket):
        if not awaiting_departure(ticket) or ticket.status.code == OPERATION_EXPIRED:
            return
        payload = ticket.payload or {}
        reason = await self.reason(ticket.aircraft_code, payload)
        if (
            not reason
            and payload.get("preflight_findings")
            and not clearance_granted(payload, ticket.decisions)
        ):
            reason = "novedades de prevuelo pendientes del visto bueno de mantenimiento"
        if not reason and ticket.status.code != FLIGHT_BLOCKED:
            return
        code = FLIGHT_BLOCKED if reason else OPERATION_PLANNED
        if (
            ticket.status.code == FLIGHT_BLOCKED
            and code == OPERATION_PLANNED
            and past_operation_date(payload, caracas_today())
        ):
            code = OPERATION_EXPIRED
        if ticket.status.code == code:
            return
        target = ticket.type.status_by_code(code)
        if target is None:
            raise RuntimeError(f"El tipo operación no tiene el estado {code}")
        before = ticket.status.name
        await self.repository.tickets.touch(ticket, status_id=target.id)
        await self.repository.tickets.record_status_change(ticket, before, target.name)
        if self.notifications and reason:
            await self.notifications.notify(
                NotificationKind.TECHNICAL_REPORT,
                "Vuelo sin autorización de despegue",
                f"{ticket.code} · {ticket.aircraft_code}: {reason}.",
                ticket,
                roles=await self.notifications._roles([ROLE_EXECUTIVE, ROLE_PILOT, ROLE_COPILOT]),
                users=[ticket.assigned_user_id],
            )

    async def sync_tail(self, tail):
        if tail:
            for ticket in await self.repository.pending_operations(tail):
                await self.sync_operation(ticket)

    async def sync_all(self):
        for ticket in await self.repository.pending_operations():
            await self.sync_operation(ticket)

    async def ground_report(self, ticket):
        tail = ticket.aircraft_code
        if not tail and ticket.parent_id:
            parent = await self.repository.tickets.get_internal(ticket.parent_id)
            tail = parent.aircraft_code if parent else None
        if not tail:
            return
        tail = tail.upper()
        sheet = await self.repository.fleet_item("aircraft_sheets", tail)
        if sheet is None:
            if await self.repository.fleet_item("aircrafts", tail):
                await self.repository.catalog.create(
                    {
                        "catalog": "aircraft_sheets",
                        "code": tail,
                        "name": tail,
                        "extra": json.dumps({"status": "grounded", "expected_return": ""}),
                        "is_system": False,
                        "is_active": True,
                        "sort_order": await self.repository.catalog.next_sort_order(
                            "aircraft_sheets"
                        ),
                    }
                )
        else:
            data = sheet_data(sheet.extra)
            if data.get("status") != "grounded":
                data["status"] = "grounded"
                data["expected_return"] = ""
                await self.repository.catalog.update(
                    sheet.id, {"extra": json.dumps(data, ensure_ascii=False)}
                )
        await self.sync_tail(tail)

    async def cancel_children(self, operation):
        for child in await self.repository.tickets.children_of(operation.id, lock=True):
            if child.status.is_final:
                continue
            target = child.type.status_by_code("cancelled")
            if target is None:
                # Preserve custom types whose configured final non-committed status has a different code.
                target = next(
                    (s for s in child.type.statuses if s.is_final and not s.counts_as_committed),
                    None,
                )
            if target is None:
                continue
            before = child.status.name
            await self.repository.tickets.touch(
                child, status_id=target.id, closed_at=datetime.now(timezone.utc)
            )
            await self.repository.tickets.record_status_change(child, before, target.name)
            await self.cancel_children(child)
