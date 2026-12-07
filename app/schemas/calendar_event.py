from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class CalendarAssignee(BaseModel):
    id: UUID
    full_name: str


class CalendarPerson(BaseModel):
    id: UUID
    full_name: str
    role_name: str


class CalendarEventBody(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    starts_at: datetime
    ends_at: datetime | None = None
    remind_minutes: int | None = Field(default=None, ge=0, le=14 * 24 * 60)
    notes: str | None = Field(default=None, max_length=1000)
    ticket_id: UUID | None = None
    assignee_ids: list[UUID] = Field(default_factory=list, max_length=30)


class CalendarEventUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    remind_minutes: int | None = Field(default=None, ge=0, le=14 * 24 * 60)
    clear_reminder: bool = False
    notes: str | None = Field(default=None, max_length=1000)
    assignee_ids: list[UUID] | None = Field(default=None, max_length=30)


class CalendarEventRead(BaseModel):
    id: UUID
    title: str
    starts_at: datetime
    ends_at: datetime | None = None
    remind_minutes: int | None = None
    notes: str | None = None
    ticket_id: UUID | None = None
    created_by_name: str
    reminded_at: datetime | None = None
    assignees: list[CalendarAssignee] = Field(default_factory=list)
