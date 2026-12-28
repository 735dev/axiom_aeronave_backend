"""General calendar. A due reminder goes to the people on the event."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import Request
from sqlalchemy import select

from app.config.notifications import NotificationKind
from app.exceptions.admin import AdminError
from app.models.access import AppUser, Role
from app.models.calendar_event import CalendarEvent, CalendarEventAssignee
from app.models.ticket import Ticket
from app.repositories.calendar_event import CalendarEventRepository
from app.services.notification_service import NotificationService
from app.utils.flow_duty import (
    FlowDecision,
    FlowField,
    FlowStep,
    FlowUser,
    flow_duties,
)
from app.utils.principal import current_principal

STALE_AFTER = timedelta(days=2)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class CalendarService:
    def __init__(
        self,
        repository: CalendarEventRepository,
        notifications: NotificationService,
        request: Request,
        airworthiness,
    ):
        self.repository = repository
        self.notifications = notifications
        self.request = request
        self.airworthiness = airworthiness

    @staticmethod
    def _read(event: CalendarEvent) -> dict:
        return {
            "id": event.id,
            "title": event.title,
            "starts_at": event.starts_at,
            "ends_at": event.ends_at,
            "remind_minutes": event.remind_minutes,
            "notes": event.notes,
            "ticket_id": event.ticket_id,
            "aircraft_code": event.aircraft_code,
            "blocks_aircraft": event.blocks_aircraft,
            "created_by_name": event.created_by_name,
            "reminded_at": event.reminded_at,
            "assignees": CalendarService._assignees(event),
            "duties": [],
            "gaps": [],
        }

    @staticmethod
    def _assignees(event: CalendarEvent) -> list[dict]:
        rows = [
            {"id": row.user_id, "full_name": row.user.full_name}
            for row in event.assignees
            if row.user is not None
        ]
        return sorted(rows, key=lambda item: item["full_name"].casefold())

    async def _users(self, ids: list[UUID]) -> list[AppUser]:
        unique: list[UUID] = []
        seen: set[UUID] = set()
        for item in ids:
            if item in seen:
                continue
            seen.add(item)
            unique.append(item)
        if len(unique) > 30:
            raise AdminError(
                "validation", "Un evento admite hasta 30 usuarios.", field="assignee_ids"
            )
        if not unique:
            return []
        rows = (
            (
                await self.repository.session.execute(
                    select(AppUser).where(AppUser.id.in_(unique), AppUser.is_active.is_(True))
                )
            )
            .scalars()
            .all()
        )
        found = {row.id: row for row in rows}
        if any(item not in found for item in unique):
            raise AdminError(
                "validation", "Alguno de esos usuarios no está activo.", field="assignee_ids"
            )
        return [found[item] for item in unique]

    @staticmethod
    def _assign(event: CalendarEvent, users: list[AppUser]) -> None:
        event.assignees = [CalendarEventAssignee(user_id=user.id, user=user) for user in users]

    def _check_window(self, starts_at: datetime, ends_at: datetime | None) -> None:
        if ends_at is not None and _aware(ends_at) < _aware(starts_at):
            raise AdminError("validation", "La hora de fin es anterior al inicio.", field="ends_at")

    @staticmethod
    def _tail(data: dict) -> tuple[str | None, bool]:
        code = str(data.get("aircraft_code") or "").strip().upper() or None
        blocks = bool(data.get("blocks_aircraft"))
        if blocks and not code:
            raise AdminError(
                "validation",
                "Indica la matrícula que queda indisponible.",
                field="aircraft_code",
            )
        if blocks and data.get("ends_at") is None:
            raise AdminError(
                "validation",
                "Un mantenimiento que deja el avión indisponible necesita hora de fin.",
                field="ends_at",
            )
        return code, blocks

    def _may_read_event(self, event: CalendarEvent) -> bool:
        principal = current_principal(self.request)
        if principal.sees_full_ticket or principal.role_code not in {
            "maintenance",
            "pilot",
            "copilot",
        }:
            return True
        own = event.created_by_id == principal.user_id or any(
            row.user_id == principal.user_id for row in event.assignees
        )
        return (
            own
            or event.blocks_aircraft
            or (event.ticket_id is not None and event.title.startswith("Vuelo "))
        )

    async def between(self, start: datetime, end: datetime) -> list[dict]:
        rows = await self.repository.between(_aware(start), _aware(end))
        return await self._with_duties([event for event in rows if self._may_read_event(event)])

    async def _with_duties(self, events: list[CalendarEvent]) -> list[dict]:
        pending = await self._duty_index(events)
        statuses = await self.airworthiness.repository.ticket_statuses(
            {event.ticket_id for event in events if event.ticket_id}
        )
        rows = []
        principal = current_principal(self.request)
        scoped_roles = {"maintenance", "pilot", "copilot"}
        limited = not principal.sees_full_ticket and principal.role_code in scoped_roles
        own_roles = (
            {principal.role_code} if principal.role_code == "maintenance" else {"pilot", "copilot"}
        )
        for event in events:
            item = self._read(event)
            if event.ticket_id in statuses:
                code, name, color = statuses[event.ticket_id]
                item.update(
                    ticket_status_code=code, ticket_status_name=name, ticket_status_color=color
                )
            duties, gaps = pending.get(event.id, ([], []))
            if limited:
                duties = [duty for duty in duties if duty["role_code"] in own_roles]
                gaps = [gap for gap in gaps if gap["role_code"] in own_roles]
                if (
                    principal.role_code == "maintenance"
                    and event.ticket_id
                    and event.title.startswith("Vuelo ")
                ):
                    item["title"] = event.title.partition(" · ")[0]
                    item["notes"] = None
                if (
                    principal.role_code in {"pilot", "copilot"}
                    and event.blocks_aircraft
                    and event.created_by_id != principal.user_id
                ):
                    item["notes"] = None
            item["duties"] = duties
            item["gaps"] = gaps
            rows.append(item)
        return rows

    async def _duty_index(self, events: list[CalendarEvent]) -> dict:
        """Open steps of each linked flight. A finished flight has nothing left to load."""
        by_ticket: dict[UUID, list[UUID]] = {}
        for event in events:
            if event.ticket_id is None:
                continue
            by_ticket.setdefault(event.ticket_id, []).append(event.id)
        if not by_ticket:
            return {}
        session = self.repository.session
        tickets = (
            (await session.execute(select(Ticket).where(Ticket.id.in_(list(by_ticket)))))
            .scalars()
            .all()
        )
        open_tickets = [
            ticket for ticket in tickets if ticket.status is None or not ticket.status.is_final
        ]
        role_ids = {
            step.role_id
            for ticket in open_tickets
            for step in ticket.type.steps
            if step.role_id is not None
        }
        roles = {}
        if role_ids:
            found_roles = await session.execute(select(Role).where(Role.id.in_(list(role_ids))))
            roles = {row.id: row for row in found_roles.scalars().all()}
        people = (
            (
                await session.execute(
                    select(AppUser)
                    .where(AppUser.is_active.is_(True))
                    .order_by(AppUser.full_name, AppUser.id)
                )
            )
            .scalars()
            .all()
        )
        grouped: dict[str, list[FlowUser]] = {}
        for person in people:
            grouped.setdefault(person.role_code, []).append(
                FlowUser(str(person.id), person.full_name)
            )
        found: dict[UUID, tuple[list[dict], list[dict]]] = {}
        for ticket in open_tickets:
            payload = ticket.payload if isinstance(ticket.payload, dict) else {}
            steps = [
                FlowStep(
                    code=step.code,
                    name=step.name,
                    role_code=roles[step.role_id].code if step.role_id in roles else "",
                    role_name=(
                        roles[step.role_id].name
                        if step.role_id in roles
                        else step.responsible_area or "Sin área"
                    ),
                    requires_signature=bool(step.requires_signature),
                )
                for step in ticket.type.steps
            ]
            fields = [
                FlowField(
                    key=field.key,
                    step_code=field.step_code or "",
                    label=field.label,
                    type=field.type,
                    depends_on=field.depends_on,
                )
                for field in ticket.type.fields
                if field.step_code and field.type == "file"
            ]
            decisions = [
                FlowDecision(
                    step_code=item.step_code,
                    decision=item.decision,
                    signed=bool(item.signed),
                )
                for item in ticket.decisions
            ]
            captain = payload.get("captain") if isinstance(payload.get("captain"), str) else None
            copilot = payload.get("copilot") if isinstance(payload.get("copilot"), str) else None
            duties, gaps = flow_duties(
                steps,
                decisions,
                grouped,
                fields,
                payload,
                captain=captain,
                copilot=copilot,
            )
            packed = (
                [
                    {
                        "step_code": duty.step_code,
                        "step_name": duty.step_name,
                        "role_code": duty.role_code,
                        "role_name": duty.role_name,
                        "user_id": UUID(duty.user_id) if duty.user_id else None,
                        "full_name": duty.full_name,
                        "pending": list(duty.pending),
                    }
                    for duty in duties
                ],
                [{"role_code": gap.role_code, "role_name": gap.role_name} for gap in gaps],
            )
            for event_id in by_ticket.get(ticket.id, []):
                found[event_id] = packed
        return found

    async def people(self) -> list[dict]:
        rows = (
            (
                await self.repository.session.execute(
                    select(AppUser)
                    .where(AppUser.is_active.is_(True))
                    .order_by(AppUser.full_name, AppUser.id)
                    .limit(500)
                )
            )
            .scalars()
            .all()
        )
        return [
            {"id": row.id, "full_name": row.full_name, "role_name": row.role_name} for row in rows
        ]

    async def create(self, data: dict) -> dict:
        self._check_window(data["starts_at"], data.get("ends_at"))
        tail, blocks = self._tail(data)
        await self.airworthiness.lock()
        if blocks:
            await self._validate_aircraft(tail)
        principal = current_principal(self.request)
        event = CalendarEvent(
            title=data["title"].strip(),
            starts_at=_aware(data["starts_at"]),
            ends_at=_aware(data["ends_at"]) if data.get("ends_at") else None,
            remind_minutes=data.get("remind_minutes"),
            notes=(data.get("notes") or "").strip() or None,
            ticket_id=data.get("ticket_id"),
            aircraft_code=tail,
            blocks_aircraft=blocks,
            created_by_id=principal.user_id,
            created_by_name=principal.full_name,
        )
        self._assign(event, await self._users(data.get("assignee_ids") or []))
        self.repository.add(event)
        await self.repository.flush()
        await self.repository.session.refresh(event)
        if blocks:
            await self.airworthiness.sync_tail(tail)
        return (await self._with_duties([event]))[0]

    async def _validate_aircraft(self, tail):
        if not await self.airworthiness.repository.fleet_item("aircrafts", tail):
            raise AdminError("validation", "La matrícula no existe.", field="aircraft_code")

    async def update(self, event_id: UUID, data: dict) -> dict:
        await self.airworthiness.lock()
        event = await self.repository.get(event_id)
        if event is None or not self._may_read_event(event):
            raise AdminError("not_found", "El evento no existe.")
        previous_tail = event.aircraft_code if event.blocks_aircraft else None
        if data.get("title"):
            event.title = data["title"].strip()
        if data.get("starts_at") is not None:
            event.starts_at = _aware(data["starts_at"])
            event.reminded_at = None
        if "ends_at" in data and data["ends_at"] is not None:
            event.ends_at = _aware(data["ends_at"])
        if data.get("clear_reminder"):
            event.remind_minutes = None
            event.reminded_at = None
        elif "remind_minutes" in data and data["remind_minutes"] is not None:
            event.remind_minutes = data["remind_minutes"]
            event.reminded_at = None
        if "notes" in data and data["notes"] is not None:
            event.notes = data["notes"].strip() or None
        if "aircraft_code" in data or "blocks_aircraft" in data:
            merged = {
                "aircraft_code": data.get("aircraft_code", event.aircraft_code),
                "blocks_aircraft": (
                    data["blocks_aircraft"]
                    if "blocks_aircraft" in data and data["blocks_aircraft"] is not None
                    else event.blocks_aircraft
                ),
                "ends_at": event.ends_at,
            }
            tail, blocks = self._tail(merged)
            event.aircraft_code = tail
            event.blocks_aircraft = blocks
        if "assignee_ids" in data:
            self._assign(event, await self._users(data.get("assignee_ids") or []))
        self._check_window(event.starts_at, event.ends_at)
        if event.blocks_aircraft:
            self._tail(
                {
                    "aircraft_code": event.aircraft_code,
                    "blocks_aircraft": True,
                    "ends_at": event.ends_at,
                }
            )
            await self._validate_aircraft(event.aircraft_code)
        await self.repository.flush()
        await self.repository.session.refresh(event)
        for tail in {previous_tail, event.aircraft_code if event.blocks_aircraft else None} - {
            None
        }:
            await self.airworthiness.sync_tail(tail)
        return (await self._with_duties([event]))[0]

    async def delete(self, event_id: UUID) -> None:
        await self.airworthiness.lock()
        event = await self.repository.get(event_id)
        if event is None or not self._may_read_event(event):
            raise AdminError("not_found", "El evento no existe.")
        tail = event.aircraft_code if event.blocks_aircraft else None
        await self.repository.delete(event)
        await self.repository.flush()
        await self.airworthiness.sync_tail(tail)

    async def dispatch_due(self) -> int:
        """Turn due reminders into notices. A reminder older than two days is marked and skipped."""
        now = datetime.now(timezone.utc)
        sent = 0
        touched = False
        for event in await self.repository.due_for_update():
            recipients = [row.user_id for row in event.assignees]
            if not recipients and event.created_by_id is not None:
                recipients = [event.created_by_id]
            if event.remind_minutes is None or not recipients:
                event.reminded_at = now
                touched = True
                continue
            remind_at = _aware(event.starts_at) - timedelta(minutes=event.remind_minutes)
            if remind_at > now:
                continue
            event.reminded_at = now
            touched = True
            if now - remind_at > STALE_AFTER:
                continue
            ticket = None
            if event.ticket_id is not None:
                ticket = await self.repository.session.get(Ticket, event.ticket_id)
            when = _aware(event.starts_at).strftime("%d-%m-%Y %H:%M")
            body = event.notes.strip() if event.notes else f"{event.title} · {when}"
            await self.notifications.notify(
                NotificationKind.CALENDAR_REMINDER,
                event.title,
                body,
                ticket=ticket,
                users=recipients,
            )
            sent += 1
        if touched:
            await self.repository.flush()
        return sent
