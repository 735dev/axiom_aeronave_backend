"""Passengers of an operation's manifest."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

_JSON_LIST = text("'[]'::jsonb")

from app.models.base import UUID_TYPE, Base, IdMixin, TimestampMixin


class TicketPassenger(IdMixin, TimestampMixin, Base):
    __tablename__ = "ticket_passenger"

    ticket_id: Mapped[UUID] = mapped_column(
        UUID_TYPE, ForeignKey("ticket.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    document: Mapped[str] = mapped_column(String(40), nullable=False)
    nationality: Mapped[str | None] = mapped_column(String(60))
    birth_date: Mapped[date | None] = mapped_column(Date)
    is_foreign: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    passport_number: Mapped[str | None] = mapped_column(String(40))
    passport_expires_on: Mapped[date | None] = mapped_column(Date)
    person_id: Mapped[UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("person.id", ondelete="SET NULL")
    )
    is_minor: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    has_disability: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    needs_wheelchair: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    has_minor_permit: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    birth_record: Mapped[str | None] = mapped_column(String(80))
    documents: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=_JSON_LIST, nullable=False
    )
    travels_with_parents: Mapped[bool | None] = mapped_column(Boolean)
    notarized_permit: Mapped[str | None] = mapped_column(String(80))
    disability_note: Mapped[str | None] = mapped_column(String(200))
    # Manifest mark. Only the pilot and the copilot change it.
    traveled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Airport where this person gets off. Empty means the final destination.
    alights_at: Mapped[str | None] = mapped_column(String(10))
    # Airport where this person is picked up. Empty means the origin of the outbound leg.
    boards_at: Mapped[str | None] = mapped_column(String(10))
    # Round trip only: out, back, or both. Empty means both ways.
    leg: Mapped[str | None] = mapped_column(String(10))
    # Reference to the stored passport image (a support of the same operation). Only the
    # reference lives here: the file itself belongs to the attachments module.
    passport_ref: Mapped[UUID | None] = mapped_column(UUID_TYPE)
    # Comparable forms, computed by the server: accent-free lowercase name and a document
    # without dots, spaces or dashes in uppercase. Searches only ever touch these.
    name_key: Mapped[str] = mapped_column(String(200), nullable=False)
    document_key: Mapped[str] = mapped_column(String(80), nullable=False)

    #: Set by the retention policy once name, document and passport reference were erased.
    anonymized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("ticket_id", "document_key", name="uq_ticket_passenger_ticket_document"),
        Index("ix_ticket_passenger_document_key", "document_key"),
        Index("ix_ticket_passenger_name_key", "name_key"),
    )
