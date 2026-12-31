"""Wires the notices to the ticket events (see `ticket_hooks.TICKET_HOOKS`).

Imported by `app.services.dependency`, which every endpoint module goes through, so the
hooks exist before the first request. Each hook runs inside the request transaction: if the
request fails, its notices disappear with it. The one exception is a refused close attempt,
whose notice is written independently (see `NotificationService.on_close_blocked`).
"""

from __future__ import annotations

from app.services.notification_service import NotificationService
from app.config.notifications import (
    NotificationKind,
    ROLE_ADMIN,
    ROLE_MAINTENANCE,
    ROLE_PILOT,
    ROLE_COPILOT,
    ROLE_EXECUTIVE,
)
from app.models.ticket import Ticket
from app.services.ticket_hooks import TICKET_HOOKS, TicketContext, TicketEvent
from app.utils.expense_forecast import build_forecast, forecast_summary


def _notifier(context: TicketContext) -> NotificationService:
    service = context.service
    return NotificationService(service.notifications, request=service.request, roles=service.roles)


async def notify_created(context: TicketContext) -> None:
    # The empty technical report opened with an operation is not a finding and must not
    # be announced as one. The pilot is included in the operation notice instead.
    if context.extra.get("system"):
        return
    await _notifier(context).on_ticket_created(context.ticket)


async def notify_status_changed(context: TicketContext) -> None:
    await _notifier(context).on_status_changed(context.ticket)


async def notify_close_blocked(context: TicketContext) -> None:
    await _notifier(context).on_close_blocked(context.ticket, context.extra["blockers"])


async def notify_attachment(context: TicketContext) -> None:
    reading = context.extra.get("reading")
    if reading is not None and reading.status == "extracted":
        await _notifier(context).on_receipt_to_validate(context.ticket, context.extra["file_name"])


def _preflight_notice_body(ticket: Ticket, *, evaluation: bool = False) -> str:
    payload = ticket.payload or {}
    fields = {field.key: field for field in ticket.type.fields}
    labels = {
        key: {option["value"]: option["label"] for option in (fields[key].options or [])}
        for key in ("preflight_findings", "preflight_ata_chapter")
        if key in fields
    }
    findings = payload.get("preflight_findings") or []
    categories = ", ".join(
        labels.get("preflight_findings", {}).get(code, code) for code in findings
    )
    chapter = payload.get("preflight_ata_chapter")
    aircraft = payload.get("aircraft") or ticket.aircraft_code
    parts = [ticket.code]
    if aircraft:
        parts.append(f"Aeronave: {aircraft}")
    if categories:
        parts.append(f"Novedades: {categories}")
    if chapter:
        parts.append(f"ATA: {labels.get('preflight_ata_chapter', {}).get(chapter, chapter)}")
    if evaluation and payload.get("preflight_maintenance_note"):
        parts.append(f"Evaluación de mantenimiento: {payload['preflight_maintenance_note']}")
    if payload.get("preflight_detail"):
        parts.append(f"Reporte de la tripulación: {payload['preflight_detail']}")
    return " · ".join(parts)


async def notify_decision(context: TicketContext) -> None:
    ticket = context.ticket
    decision = context.extra.get("decision")
    if decision != "done" and not (
        decision == "rejected" and context.extra.get("step_code") == "preflight_clearance"
    ):
        return
    payload = ticket.payload or {}
    step = context.extra.get("step_code")
    service = _notifier(context)
    if (
        ticket.type.code == "operation"
        and step == "preflight"
        and payload.get("preflight_findings")
    ):
        await service.notify(
            NotificationKind.TECHNICAL_REPORT,
            "Novedades de prevuelo: vuelo pendiente de visto bueno",
            _preflight_notice_body(ticket),
            ticket,
            roles=await service._roles([ROLE_MAINTENANCE]),
        )
    elif ticket.type.code == "operation" and step == "ground":
        forecast = build_forecast(payload)
        if forecast.lines:
            await service.notify(
                NotificationKind.EXPENSE_FORECAST,
                "Gastos previstos de la operación",
                forecast_summary(ticket.code, forecast),
                ticket,
                roles=await service._roles([ROLE_ADMIN]),
            )
    elif ticket.type.code == "operation" and step == "preflight_clearance":
        await service.notify(
            (
                NotificationKind.AIRCRAFT_AVAILABLE
                if decision == "done"
                else NotificationKind.TECHNICAL_REPORT
            ),
            (
                "Visto bueno de prevuelo registrado"
                if decision == "done"
                else "Vuelo sin autorización de mantenimiento"
            ),
            _preflight_notice_body(ticket, evaluation=True),
            ticket,
            roles=await service._roles([ROLE_PILOT, ROLE_COPILOT, ROLE_EXECUTIVE]),
        )
    elif (
        ticket.type.code == "technical_report"
        and step == "report"
        and payload.get("has_finding") is True
    ):
        await service.notify(
            NotificationKind.TECHNICAL_REPORT,
            "Novedad de la aeronave después del vuelo",
            f"{ticket.parent_code or ticket.code} · {payload.get('description') or ''}",
            ticket,
            roles=await service._roles([ROLE_MAINTENANCE]),
        )


def register() -> None:
    """Idempotent: importing twice never doubles a notice."""
    wiring = {
        TicketEvent.CREATED: notify_created,
        TicketEvent.STATUS_CHANGED: notify_status_changed,
        TicketEvent.CLOSE_BLOCKED: notify_close_blocked,
        TicketEvent.ATTACHMENT_ADDED: notify_attachment,
        TicketEvent.DECISION: notify_decision,
    }
    for event, hook in wiring.items():
        if hook not in TICKET_HOOKS[event]:
            TICKET_HOOKS[event].append(hook)


register()
