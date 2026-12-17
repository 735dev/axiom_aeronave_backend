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
    is_foreign: bool = False
    # Optional on create. Empty means the server assigns the next CL- number.
    code: OptionalText = Field(default=None, max_length=20)


class ClientUpdate(RequestModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=PASSENGER_NAME_MAX)
    kind: str | None = Field(default=None, min_length=1, max_length=20)
    document_type: str | None = Field(default=None, min_length=1, max_length=20)
    document_number: str | None = Field(
        default=None, min_length=1, max_length=PASSENGER_DOCUMENT_MAX
    )
    passport_number: OptionalText = Field(default=None, max_length=PASSENGER_DOCUMENT_MAX)
    is_foreign: bool | None = None
    is_active: bool | None = None
    # Sent only to refuse a change. The stored code stays.
    code: OptionalText = Field(default=None, max_length=20)


class ClientRead(BaseModel):
    id: UUID
    code: str
    full_name: str
    kind: str
    document_type: str
    document_number: str
    passport_number: str | None = None
    is_foreign: bool = False
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PersonDocumentBody(RequestModel):
    kind: str = Field(min_length=1, max_length=40)
    number: str = Field(default="", max_length=80)
    label: OptionalText = Field(default=None, max_length=80)
    file_name: OptionalText = Field(default=None, max_length=200)


class PersonDocumentRead(BaseModel):
    kind: str
    number: str
    label: str | None = None
    file_name: str | None = None


class PersonBody(RequestModel):
    client_id: UUID
    full_name: str = Field(min_length=1, max_length=PASSENGER_NAME_MAX)
    nationality: str = Field(min_length=1, max_length=PASSENGER_NATIONALITY_MAX)
    birth_date: date
    is_foreign: bool = False
    document: str = Field(default="", max_length=PASSENGER_DOCUMENT_MAX)
    passport_number: OptionalText = Field(default=None, max_length=PASSENGER_DOCUMENT_MAX)
    passport_expires_on: date | None = None
    birth_record: OptionalText = Field(default=None, max_length=80)
    documents: list[PersonDocumentBody] = Field(default_factory=list, max_length=12)
    travels_with_parents: bool | None = None
    notarized_permit: OptionalText = Field(default=None, max_length=80)
    has_disability: bool = False
    disability_note: OptionalText = Field(default=None, max_length=200)
    flight_status: str = Field(default="fit", max_length=10)
    is_active: bool = True


class PersonUpdate(RequestModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=PASSENGER_NAME_MAX)
    nationality: str | None = Field(
        default=None, min_length=1, max_length=PASSENGER_NATIONALITY_MAX
    )
    birth_date: date | None = None
    is_foreign: bool | None = None
    document: str | None = Field(default=None, max_length=PASSENGER_DOCUMENT_MAX)
    passport_number: OptionalText = Field(default=None, max_length=PASSENGER_DOCUMENT_MAX)
    passport_expires_on: date | None = None
    birth_record: OptionalText = Field(default=None, max_length=80)
    documents: list[PersonDocumentBody] | None = Field(default=None, max_length=12)
    travels_with_parents: bool | None = None
    notarized_permit: OptionalText = Field(default=None, max_length=80)
    has_disability: bool | None = None
    disability_note: OptionalText = Field(default=None, max_length=200)
    flight_status: str | None = Field(default=None, max_length=10)
    is_active: bool | None = None


class PersonRead(BaseModel):
    id: UUID
    client_id: UUID
    client_name: str
    client_code: str = ""
    full_name: str
    nationality: str
    birth_date: date
    is_foreign: bool
    document: str
    passport_number: str | None = None
    passport_expires_on: date | None = None
    birth_record: str | None = None
    documents: list[PersonDocumentRead] = Field(default_factory=list)
    travels_with_parents: bool | None = None
    notarized_permit: str | None = None
    has_disability: bool = False
    disability_note: str | None = None
    flight_status: str = "fit"
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
