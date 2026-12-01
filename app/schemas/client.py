from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.config.closing import (
    PASSENGER_DOCUMENT_MAX,
    PASSENGER_NAME_MAX,
    PASSENGER_NATIONALITY_MAX,
)
from app.schemas.common import OptionalText, RequestModel


class ClientBody(RequestModel):
    full_name: str = Field(min_length=1, max_length=PASSENGER_NAME_MAX)
    kind: str = Field(min_length=1, max_length=20)
    document_type: str = Field(min_length=1, max_length=20)
    document_number: str = Field(min_length=1, max_length=PASSENGER_DOCUMENT_MAX)
    passport_number: OptionalText = Field(default=None, max_length=PASSENGER_DOCUMENT_MAX)


class ClientUpdate(RequestModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=PASSENGER_NAME_MAX)
    kind: str | None = Field(default=None, min_length=1, max_length=20)
    document_type: str | None = Field(default=None, min_length=1, max_length=20)
    document_number: str | None = Field(default=None, min_length=1, max_length=PASSENGER_DOCUMENT_MAX)
    passport_number: OptionalText = Field(default=None, max_length=PASSENGER_DOCUMENT_MAX)
    is_active: bool | None = None


class ClientRead(BaseModel):
    id: UUID
    code: str
    full_name: str
    kind: str
    document_type: str
    document_number: str
    passport_number: str | None = None
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PersonBody(RequestModel):
    client_id: UUID
    full_name: str = Field(min_length=1, max_length=PASSENGER_NAME_MAX)
    nationality: str = Field(min_length=1, max_length=PASSENGER_NATIONALITY_MAX)
    birth_date: date
    is_foreign: bool = False
    document: str = Field(default="", max_length=PASSENGER_DOCUMENT_MAX)
    passport_number: OptionalText = Field(default=None, max_length=PASSENGER_DOCUMENT_MAX)
    passport_expires_on: date | None = None


class PersonUpdate(RequestModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=PASSENGER_NAME_MAX)
    nationality: str | None = Field(default=None, min_length=1, max_length=PASSENGER_NATIONALITY_MAX)
    birth_date: date | None = None
    is_foreign: bool | None = None
    document: str | None = Field(default=None, max_length=PASSENGER_DOCUMENT_MAX)
    passport_number: OptionalText = Field(default=None, max_length=PASSENGER_DOCUMENT_MAX)
    passport_expires_on: date | None = None
    is_active: bool | None = None


class PersonRead(BaseModel):
    id: UUID
    client_id: UUID
    client_name: str
    full_name: str
    nationality: str
    birth_date: date
    is_foreign: bool
    document: str
    passport_number: str | None = None
    passport_expires_on: date | None = None
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
