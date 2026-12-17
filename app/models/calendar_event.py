"""A dated item on the general calendar, with an optional reminder."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.access import AppUser
from app.models.base import UUID_TYPE, Base, IdMixin, TimestampMixin


class CalendarEvent(IdMixin, TimestampMixin, Base):
    __tablename__ = "calendar_event"

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Minutes before starts_at. Null means no reminder.
    remind_minutes: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)
    aircraft_code: Mapped[str | None] = mapped_column(String(20))
    blocks_aircraft: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ticket_id: Mapped[UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("ticket.id", ondelete="SET NULL"), index=True
    )
    created_by_id: Mapped[UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("app_user.id", ondelete="SET NULL")
    )
    created_by_name: Mapped[str] = mapped_column(String(150), nullable=False)
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    assignees: Mapped[list["CalendarEventAssignee"]] = relationship(
        lazy="selectin",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class CalendarEventAssignee(Base):
    """A person on the event. Several rows means several people, including the author."""

    __tablename__ = "calendar_event_assignee"

    event_id: Mapped[UUID] = mapped_column(
        UUID_TYPE, ForeignKey("calendar_event.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        UUID_TYPE, ForeignKey("app_user.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    user: Mapped[AppUser] = relationship(AppUser, lazy="selectin")
