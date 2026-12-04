"""General calendar. A due reminder becomes one notice for whoever created the event."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import Request

from app.config.notifications import NotificationKind
from app.exceptions.admin import AdminError
from app.models.calendar_event import CalendarEvent
from app.models.ticket import Ticket
from app.repositories.calendar_event import CalendarEventRepository
from app.services.notification_service import NotificationService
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
    ):
        self.repository = repository
        self.notifications = notifications
        self.request = request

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
            "created_by_name": event.created_by_name,
            "reminded_at": event.reminded_at,
        }

    def _check_window(self, starts_at: datetime, ends_at: datetime | None) -> None:
        if ends_at is not None and _aware(ends_at) < _aware(starts_at):
            raise AdminError("validation", "La hora de fin es anterior al inicio.", field="ends_at")

    async def between(self, start: datetime, end: datetime) -> list[dict]:
        rows = await self.repository.between(_aware(start), _aware(end))
        return [self._read(row) for row in rows]

    async def create(self, data: dict) -> dict:
        self._check_window(data["starts_at"], data.get("ends_at"))
        principal = current_principal(self.request)
        event = CalendarEvent(
            title=data["title"].strip(),
            starts_at=_aware(data["starts_at"]),
            ends_at=_aware(data["ends_at"]) if data.get("ends_at") else None,
            remind_minutes=data.get("remind_minutes"),
            notes=(data.get("notes") or "").strip() or None,
            ticket_id=data.get("ticket_id"),
            created_by_id=principal.user_id,
            created_by_name=principal.full_name,
        )
        self.repository.add(event)
        await self.repository.flush()
        await self.repository.session.refresh(event)
        return self._read(event)

    async def update(self, event_id: UUID, data: dict) -> dict:
        event = await self.repository.get(event_id)
        if event is None:
            raise AdminError("not_found", "El evento no existe.")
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
        self._check_window(event.starts_at, event.ends_at)
        await self.repository.flush()
        return self._read(event)

    async def delete(self, event_id: UUID) -> None:
        event = await self.repository.get(event_id)
        if event is None:
            raise AdminError("not_found", "El evento no existe.")
        await self.repository.delete(event)
        await self.repository.flush()

    async def dispatch_due(self) -> int:
        """Turn due reminders into notices. A reminder older than two days is marked and skipped."""
        now = datetime.now(timezone.utc)
        sent = 0
        touched = False
        for event in await self.repository.due_for_update():
            if event.remind_minutes is None or event.created_by_id is None:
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
                users=[event.created_by_id],
            )
            sent += 1
        if touched:
            await self.repository.flush()
        return sent
