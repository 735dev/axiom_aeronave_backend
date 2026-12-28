from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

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


@router.get(
    "/for-ticket/{ticket_id}/", response_model=InvoiceLookup, summary="Invoice of one operation"
)
async def invoice_for_ticket(
    ticket_id: UUID, service: InvoiceService = Depends(get_invoice_service)
):
    return await service.for_ticket(ticket_id)


@router.get(
    "/candidates/",
    response_model=list[InvoiceCandidate],
    summary="Operations still without an invoice",
)
async def invoice_candidates(
    client_id: UUID = Query(),
    service: InvoiceService = Depends(get_invoice_service),
):
    return await service.candidates(client_id)


@router.post(
    "/", response_model=InvoiceRead, status_code=status.HTTP_201_CREATED, summary="Group operations"
)
async def create_invoice(
    data: InvoiceCreate, service: InvoiceService = Depends(get_invoice_service)
):
    return await service.create(data.ticket_ids, data.note)


@router.post("/{invoice_id}/tickets/", response_model=InvoiceRead, summary="Add an operation")
async def add_invoice_ticket(
    invoice_id: UUID, data: InvoiceAdd, service: InvoiceService = Depends(get_invoice_service)
):
    return await service.add(invoice_id, data.ticket_id)


@router.delete(
    "/{invoice_id}/tickets/{ticket_id}/",
    response_model=InvoiceRead,
    summary="Take an operation off the invoice",
)
async def remove_invoice_ticket(
    invoice_id: UUID, ticket_id: UUID, service: InvoiceService = Depends(get_invoice_service)
):
    return await service.remove(invoice_id, ticket_id)
