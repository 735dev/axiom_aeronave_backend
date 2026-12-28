"""Group several operation tickets of one client under a shared invoice number."""

from __future__ import annotations

from uuid import UUID

from fastapi import Request

from app.exceptions.admin import AdminError
from app.models.invoice import Invoice, InvoiceTicket
from app.models.ticket import Ticket
from app.repositories.invoice import InvoiceRepository
from app.repositories.ticket import TicketRepository
from app.utils.invoices import grouping_error
from app.utils.principal import current_principal

INVOICE_SERIES = "invoice"


def invoice_number(value: int) -> str:
    return f"FAC-{value:04d}"


class InvoiceService:
    def __init__(self, repository: InvoiceRepository, tickets: TicketRepository, request: Request):
        self.repository = repository
        self.tickets = tickets
        self.request = request

    def _read(self, invoice: Invoice) -> dict:
        lines = sorted(invoice.lines, key=lambda line: line.ticket.code)
        return {
            "id": invoice.id,
            "number": invoice.number,
            "client_id": invoice.client_id,
            "client_name": invoice.client.full_name if invoice.client is not None else "",
            "note": invoice.note,
            "tickets": [
                {"ticket_id": line.ticket_id, "code": line.ticket.code, "title": line.ticket.title}
                for line in lines
            ],
            "created_at": invoice.created_at,
        }

    async def for_ticket(self, ticket_id: UUID) -> dict:
        invoice = await self.repository.for_ticket(ticket_id)
        return {"invoice": None if invoice is None else self._read(invoice)}

    async def candidates(self, client_id: UUID) -> list[dict]:
        rows = await self.repository.candidates(client_id)
        return [{"id": row.id, "code": row.code, "title": row.title} for row in rows]

    async def _checked(self, ids: list[UUID]) -> list[Ticket]:
        unique = list(dict.fromkeys(ids))
        found = await self.repository.tickets(unique)
        if len(found) != len(unique):
            raise AdminError("not_found", "Una de las operaciones no existe.", field="ticket_ids")
        message = grouping_error([(ticket.type.is_root, ticket.client_id) for ticket in found])
        if message:
            raise AdminError("validation", message, field="ticket_ids")
        return found

    async def create(self, ticket_ids: list[UUID], note: str | None) -> dict:
        found = await self._checked(ticket_ids)
        for ticket in found:
            if await self.repository.for_ticket(ticket.id) is not None:
                raise AdminError(
                    "validation",
                    f"{ticket.code} ya está en una factura.",
                    field="ticket_ids",
                )
        principal = current_principal(self.request)
        number = invoice_number(await self.tickets.next_number(INVOICE_SERIES))
        invoice = Invoice(
            number=number,
            client_id=found[0].client_id,
            note=(note or "").strip() or None,
            created_by_id=principal.user_id,
            created_by_name=principal.full_name,
            lines=[InvoiceTicket(ticket_id=ticket.id) for ticket in found],
        )
        self.repository.add(invoice)
        await self.repository.flush()
        await self.repository.session.refresh(invoice)
        stored = await self.repository.get(invoice.id)
        return self._read(stored if stored is not None else invoice)

    async def add(self, invoice_id: UUID, ticket_id: UUID) -> dict:
        invoice = await self.repository.get(invoice_id)
        if invoice is None:
            raise AdminError("not_found", "La factura no existe.")
        found = await self._checked([ticket_id])
        ticket = found[0]
        if ticket.client_id != invoice.client_id:
            raise AdminError(
                "validation",
                "La operación es de otro cliente.",
                field="ticket_id",
            )
        current = await self.repository.for_ticket(ticket.id)
        if current is not None and current.id != invoice.id:
            raise AdminError(
                "validation", f"{ticket.code} ya está en una factura.", field="ticket_id"
            )
        if current is None:
            invoice.lines.append(InvoiceTicket(ticket_id=ticket.id))
            await self.repository.flush()
        stored = await self.repository.get(invoice.id)
        return self._read(stored if stored is not None else invoice)

    async def remove(self, invoice_id: UUID, ticket_id: UUID) -> dict:
        invoice = await self.repository.get(invoice_id)
        if invoice is None:
            raise AdminError("not_found", "La factura no existe.")
        target = next((line for line in invoice.lines if line.ticket_id == ticket_id), None)
        if target is None:
            raise AdminError("not_found", "Esa operación no está en la factura.")
        if len(invoice.lines) == 1:
            raise AdminError(
                "validation",
                "La factura tiene que quedarse con al menos una operación.",
                field="ticket_id",
            )
        invoice.lines.remove(target)
        await self.repository.session.delete(target)
        await self.repository.flush()
        self.repository.session.expunge(invoice)
        stored = await self.repository.get(invoice.id)
        if stored is None:
            raise AdminError("not_found", "La factura no existe.")
        return self._read(stored)
