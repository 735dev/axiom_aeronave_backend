from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class InvoiceTicketRead(BaseModel):
    ticket_id: UUID
    code: str
    title: str


class InvoiceRead(BaseModel):
    id: UUID
    number: str
    client_id: UUID
    client_name: str
    note: str | None = None
    tickets: list[InvoiceTicketRead]
    created_at: datetime


class InvoiceLookup(BaseModel):
    invoice: InvoiceRead | None = None


class InvoiceCreate(BaseModel):
    ticket_ids: list[UUID] = Field(min_length=1, max_length=50)
    note: str | None = Field(default=None, max_length=500)


class InvoiceAdd(BaseModel):
    ticket_id: UUID


class InvoiceCandidate(BaseModel):
    id: UUID
    code: str
    title: str
