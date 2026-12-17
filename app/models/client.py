"""Clients of an operation and the people who belong to them."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

_JSON_LIST = text("'[]'::jsonb")

from app.models.base import UUID_TYPE, Base, IdMixin, TimestampMixin


class Client(IdMixin, TimestampMixin, Base):
    __tablename__ = "client"

    code: Mapped[str] = mapped_column(String(20), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    document_type: Mapped[str] = mapped_column(String(20), nullable=False)
    document_number: Mapped[str] = mapped_column(String(40), nullable=False)
    passport_number: Mapped[str | None] = mapped_column(String(40))
    is_foreign: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    name_key: Mapped[str] = mapped_column(String(200), nullable=False)
    document_key: Mapped[str] = mapped_column(String(60), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (
        UniqueConstraint("code", name="uq_client_code"),
        UniqueConstraint("document_key", name="uq_client_document_key"),
    )


class Person(IdMixin, TimestampMixin, Base):
    __tablename__ = "person"

    client_id: Mapped[UUID] = mapped_column(
        UUID_TYPE, ForeignKey("client.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    nationality: Mapped[str] = mapped_column(String(60), nullable=False)
    birth_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_foreign: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    document: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    passport_number: Mapped[str | None] = mapped_column(String(40))
    passport_expires_on: Mapped[date | None] = mapped_column(Date)
    birth_record: Mapped[str | None] = mapped_column(String(80))
    # One or more attached documents: cédula, passport, birth record, notarized permit, other.
    documents: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=_JSON_LIST, nullable=False
    )
    travels_with_parents: Mapped[bool | None] = mapped_column(Boolean)
    notarized_permit: Mapped[str | None] = mapped_column(String(80))
    has_disability: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    disability_note: Mapped[str | None] = mapped_column(String(200))
    # fit: apta para volar. unfit: the manifest must reject this person.
    flight_status: Mapped[str] = mapped_column(String(10), default="fit", nullable=False)
    name_key: Mapped[str] = mapped_column(String(200), nullable=False)
    document_key: Mapped[str] = mapped_column(String(80), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    client: Mapped[Client] = relationship(Client, lazy="selectin")

    __table_args__ = (
        UniqueConstraint("client_id", "document_key", name="uq_person_client_document"),
        CheckConstraint("flight_status IN ('fit', 'unfit')", name="flight_status"),
    )
