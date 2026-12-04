"""One invoice number shared by several operation tickets of the same client."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import UUID_TYPE, Base, IdMixin, TimestampMixin
from app.models.client import Client
from app.models.ticket import Ticket


class Invoice(IdMixin, TimestampMixin, Base):
    __tablename__ = "invoice"

    number: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    client_id: Mapped[UUID] = mapped_column(
        UUID_TYPE, ForeignKey("client.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    note: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("app_user.id", ondelete="SET NULL")
    )
    created_by_name: Mapped[str] = mapped_column(String(150), nullable=False)

    client: Mapped[Client] = relationship(Client, lazy="selectin")
    lines: Mapped[list["InvoiceTicket"]] = relationship(
        "InvoiceTicket",
        lazy="selectin",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class InvoiceTicket(IdMixin, Base):
    __tablename__ = "invoice_ticket"

    invoice_id: Mapped[UUID] = mapped_column(
        UUID_TYPE, ForeignKey("invoice.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ticket_id: Mapped[UUID] = mapped_column(
        UUID_TYPE, ForeignKey("ticket.id", ondelete="RESTRICT"), nullable=False
    )
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )

    ticket: Mapped[Ticket] = relationship(Ticket, lazy="selectin")

    __table_args__ = (UniqueConstraint("ticket_id", name="uq_invoice_ticket_ticket_id"),)
