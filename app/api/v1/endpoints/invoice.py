from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from fastapi_restful.cbv import cbv

from app.schemas.invoice import (
    InvoiceAdd,
    InvoiceCandidate,
    InvoiceCreate,
    InvoiceLookup,
    InvoiceRead,
)
from app.services.dependency import get_invoice_service
from app.services.invoice_service import InvoiceService

router = APIRouter(prefix="/invoices", tags=["Invoices"])


@cbv(router)
class InvoiceController:
    service: InvoiceService = Depends(get_invoice_service)

    @router.get(
        "/for-ticket/{ticket_id}/", response_model=InvoiceLookup, summary="Invoice of one operation"
    )
    async def invoice_for_ticket(self, ticket_id: UUID):
        return await self.service.for_ticket(ticket_id)

    @router.get(
        "/candidates/",
        response_model=list[InvoiceCandidate],
        summary="Operations still without an invoice",
    )
    async def invoice_candidates(
        self,
        client_id: UUID = Query(),
    ):
        return await self.service.candidates(client_id)

    @router.post(
        "/",
        response_model=InvoiceRead,
        status_code=status.HTTP_201_CREATED,
        summary="Group operations",
    )
    async def create_invoice(self, data: InvoiceCreate):
        return await self.service.create(data.ticket_ids, data.note)

    @router.post("/{invoice_id}/tickets/", response_model=InvoiceRead, summary="Add an operation")
    async def add_invoice_ticket(self, invoice_id: UUID, data: InvoiceAdd):
        return await self.service.add(invoice_id, data.ticket_id)

    @router.delete(
        "/{invoice_id}/tickets/{ticket_id}/",
        response_model=InvoiceRead,
        summary="Take an operation off the invoice",
    )
    async def remove_invoice_ticket(self, invoice_id: UUID, ticket_id: UUID):
        return await self.service.remove(invoice_id, ticket_id)
