"""Invoice rows and the operation tickets that share one number."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.models.invoice import Invoice, InvoiceTicket
from app.models.ticket import Ticket, TicketType


class InvoiceRepository:
    def __init__(self, session) -> None:
        self.session = session

    async def get(self, invoice_id: UUID) -> Invoice | None:
        query = (
            select(Invoice)
            .where(Invoice.id == invoice_id)
            .options(
                selectinload(Invoice.client),
                selectinload(Invoice.lines).selectinload(InvoiceTicket.ticket),
            )
        )
        return (await self.session.execute(query)).scalar_one_or_none()

    async def for_ticket(self, ticket_id: UUID) -> Invoice | None:
        query = (
            select(Invoice)
            .join(InvoiceTicket, InvoiceTicket.invoice_id == Invoice.id)
            .where(InvoiceTicket.ticket_id == ticket_id)
            .options(
                selectinload(Invoice.client),
                selectinload(Invoice.lines).selectinload(InvoiceTicket.ticket),
            )
        )
        return (await self.session.execute(query)).scalar_one_or_none()

    async def tickets(self, ids: list[UUID]) -> list[Ticket]:
        if not ids:
            return []
        query = select(Ticket).where(Ticket.id.in_(ids))
        found = list((await self.session.execute(query)).scalars().all())
        order = {ticket_id: index for index, ticket_id in enumerate(ids)}
        found.sort(key=lambda ticket: order.get(ticket.id, 0))
        return found

    async def candidates(self, client_id: UUID) -> list[Ticket]:
        invoiced = select(InvoiceTicket.ticket_id)
        query = (
            select(Ticket)
            .join(TicketType, TicketType.id == Ticket.type_id)
            .where(
                Ticket.client_id == client_id,
                TicketType.is_root.is_(True),
                Ticket.id.not_in(invoiced),
            )
            .order_by(Ticket.code)
        )
        return list((await self.session.execute(query)).scalars().all())

    def add(self, invoice: Invoice) -> None:
        self.session.add(invoice)

    async def flush(self) -> None:
        await self.session.flush()

    async def refresh(self, invoice: Invoice) -> None:
        await self.session.refresh(invoice)

    async def delete_line(self, line: InvoiceTicket) -> None:
        await self.session.delete(line)

    def forget(self, invoice: Invoice) -> None:
        """Drop it from the session so the next read comes from the database."""
        self.session.expunge(invoice)
