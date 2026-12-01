"""Clients of an operation and the people who belong to them."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import Boolean, Date, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import UUID_TYPE, Base, IdMixin, TimestampMixin


class Client(IdMixin, TimestampMixin, Base):
    __tablename__ = "client"

    code: Mapped[str] = mapped_column(String(20), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    document_type: Mapped[str] = mapped_column(String(20), nullable=False)
    document_number: Mapped[str] = mapped_column(String(40), nullable=False)
    passport_number: Mapped[str | None] = mapped_column(String(40))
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
    name_key: Mapped[str] = mapped_column(String(200), nullable=False)
    document_key: Mapped[str] = mapped_column(String(40), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    client: Mapped[Client] = relationship(Client, lazy="selectin")

    __table_args__ = (
        UniqueConstraint("client_id", "document_key", name="uq_person_client_document"),
    )
