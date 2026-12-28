"""Calendar rows. Due reminders are locked so two polls do not both send them."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import select

from app.models.access import AppUser
from app.models.calendar_event import CalendarEvent
from app.models.ticket import Ticket


class CalendarEventRepository:
    def __init__(self, session) -> None:
        self.session = session

    async def get(self, event_id: UUID) -> CalendarEvent | None:
        return await self.session.get(CalendarEvent, event_id)

    async def flight_for(self, ticket_id: UUID) -> CalendarEvent | None:
        """The event this operation keeps on the calendar. A hand-made reminder stays."""
        query = (
            select(CalendarEvent)
            .where(
                CalendarEvent.ticket_id == ticket_id,
                CalendarEvent.title.like("Vuelo %"),
            )
            .order_by(CalendarEvent.starts_at)
            .limit(1)
        )
        return (await self.session.execute(query)).scalars().first()

    async def between(self, start: datetime, end: datetime) -> list[CalendarEvent]:
        query = (
            select(CalendarEvent)
            .where(CalendarEvent.starts_at >= start, CalendarEvent.starts_at < end)
            .order_by(CalendarEvent.starts_at)
            .limit(200)
        )
        return list((await self.session.execute(query)).scalars().all())

    async def due_for_update(self) -> list[CalendarEvent]:
        query = (
            select(CalendarEvent)
            .where(
                CalendarEvent.remind_minutes.is_not(None),
                CalendarEvent.reminded_at.is_(None),
            )
            .order_by(CalendarEvent.starts_at)
            .limit(50)
            .with_for_update(skip_locked=True)
        )
        return list((await self.session.execute(query)).scalars().all())

    def add(self, event: CalendarEvent) -> None:
        self.session.add(event)

    async def delete(self, event: CalendarEvent) -> None:
        await self.session.delete(event)

    async def flush(self) -> None:
        await self.session.flush()

    async def refresh(self, event: CalendarEvent) -> None:
        await self.session.refresh(event)

    async def active_users(self, ids: list[UUID]) -> list[AppUser]:
        query = select(AppUser).where(AppUser.id.in_(ids), AppUser.is_active.is_(True))
        return list((await self.session.execute(query)).scalars().all())

    async def assignable_users(self) -> list[AppUser]:
        query = (
            select(AppUser)
            .where(AppUser.is_active.is_(True))
            .order_by(AppUser.full_name, AppUser.id)
            .limit(500)
        )
        return list((await self.session.execute(query)).scalars().all())

    async def ticket(self, ticket_id: UUID) -> Ticket | None:
        """The linked flight, unscoped: the reminder runs without a signed-in user."""
        return await self.session.get(Ticket, ticket_id)
