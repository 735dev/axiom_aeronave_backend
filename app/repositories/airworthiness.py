"""Shared, transaction-scoped reads and writes for aircraft availability."""

from sqlalchemy import delete, func, select
from sqlalchemy.orm import aliased

from app.models.calendar_event import CalendarEvent
from app.models.catalog import CatalogItem
from app.models.ticket import Ticket, TicketType, TicketTypeStatus
from app.repositories.catalog import CatalogItemRepository
from app.repositories.ticket import TicketRepository


class AirworthinessRepository:
    def __init__(self, session):
        self.session = session
        self.catalog = CatalogItemRepository(session)
        self.tickets = TicketRepository(session)

    async def lock(self):
        # All mutations that can affect flight availability take this lock before ticket rows.
        await self.session.execute(select(func.pg_advisory_xact_lock(0x6165726F6176)))

    async def fleet_item(self, catalog, tail):
        query = (
            select(CatalogItem)
            .where(CatalogItem.catalog == catalog, func.upper(CatalogItem.code) == tail.upper())
            .order_by((CatalogItem.code == tail).desc())
        )
        return (await self.session.execute(query)).scalars().first()

    async def blocks(self, tail):
        query = (
            select(CalendarEvent)
            .where(
                CalendarEvent.blocks_aircraft.is_(True),
                func.upper(CalendarEvent.aircraft_code) == tail,
            )
            .order_by(CalendarEvent.starts_at, CalendarEvent.id)
        )
        return list((await self.session.execute(query)).scalars())

    def _grounded_reports_query(self, tail=None):
        parent = aliased(Ticket)
        parent_status = aliased(TicketTypeStatus)
        query = (
            select(Ticket)
            .join(TicketType, Ticket.type_id == TicketType.id)
            .join(TicketTypeStatus, Ticket.status_id == TicketTypeStatus.id)
            .outerjoin(parent, Ticket.parent_id == parent.id)
            .outerjoin(parent_status, parent.status_id == parent_status.id)
            .where(
                TicketType.code == "technical_report",
                TicketTypeStatus.code == "grounded",
                (parent_status.code.is_(None) | (parent_status.code != "cancelled")),
            )
            .order_by(Ticket.code)
        )
        if tail is not None:
            query = query.where(
                func.upper(func.coalesce(Ticket.aircraft_code, parent.aircraft_code))
                == tail.upper()
            )
        return query

    async def grounded_reports(self):
        return list((await self.session.execute(self._grounded_reports_query())).scalars())

    async def grounded_report(self, tail):
        query = self._grounded_reports_query(tail).limit(1)
        return (await self.session.execute(query)).scalars().first()

    async def pending_operations(self, tail=None):
        query = (
            select(Ticket)
            .join(TicketType, Ticket.type_id == TicketType.id)
            .join(TicketTypeStatus, Ticket.status_id == TicketTypeStatus.id)
            .where(
                TicketType.code == "operation",
                TicketTypeStatus.is_final.is_(False),
                TicketTypeStatus.code != "expired",
            )
            .order_by(Ticket.code)
            .with_for_update(of=Ticket)
        )
        if tail is not None:
            query = query.where(func.upper(Ticket.aircraft_code) == tail.upper())
        return list((await self.session.execute(query)).scalars())

    async def cancelled_operations_with_open_children(self):
        child = aliased(Ticket)
        child_type = aliased(TicketType)
        child_status = aliased(TicketTypeStatus)
        query = (
            select(Ticket)
            .join(TicketType, Ticket.type_id == TicketType.id)
            .join(TicketTypeStatus, Ticket.status_id == TicketTypeStatus.id)
            .where(TicketType.code == "operation", TicketTypeStatus.code == "cancelled")
            .where(
                select(child.id)
                .join(child_type, child.type_id == child_type.id)
                .join(child_status, child.status_id == child_status.id)
                .where(
                    child.parent_id == Ticket.id,
                    child_type.code.in_(["technical_report", "expense", "inac_permit"]),
                    child_status.is_final.is_(False),
                )
                .exists()
            )
        )
        return list((await self.session.execute(query)).scalars())

    async def remove_cancelled_flight_events(self):
        cancelled = (
            select(Ticket.id)
            .join(TicketType, Ticket.type_id == TicketType.id)
            .join(TicketTypeStatus, Ticket.status_id == TicketTypeStatus.id)
            .where(TicketType.code == "operation", TicketTypeStatus.code == "cancelled")
        )
        result = await self.session.execute(
            delete(CalendarEvent).where(
                CalendarEvent.ticket_id.in_(cancelled), CalendarEvent.title.like("Vuelo %")
            )
        )
        return result.rowcount

    async def ticket_statuses(self, ids):
        if not ids:
            return {}
        rows = await self.session.execute(
            select(Ticket.id, TicketTypeStatus.code, TicketTypeStatus.name, TicketTypeStatus.color)
            .join(TicketTypeStatus, Ticket.status_id == TicketTypeStatus.id)
            .where(Ticket.id.in_(ids))
        )
        return {key: (code, name, color) for key, code, name, color in rows}
