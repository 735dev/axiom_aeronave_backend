from __future__ import annotations

from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.config.closing import (
    MAX_PASSENGERS_PER_MANIFEST,
    PASSENGER_DOCUMENT_MAX,
    PASSENGER_NAME_MAX,
    PASSENGER_NATIONALITY_MAX,
)
from app.schemas.client import PersonDocumentBody, PersonDocumentRead
from app.schemas.common import OptionalText, RequestModel


class PassengerDocumentBody(PersonDocumentBody):
    attachment_id: UUID | None = None


class PassengerDocumentRead(PersonDocumentRead):
    attachment_id: UUID | None = None


class PassengerBody(RequestModel):
    """What a client may set. The comparable forms and the position are the server's."""

    full_name: str = Field(min_length=1, max_length=PASSENGER_NAME_MAX)
    document: str = Field(default="", max_length=PASSENGER_DOCUMENT_MAX)
    nationality: str = Field(min_length=1, max_length=PASSENGER_NATIONALITY_MAX)
    birth_date: date
    is_foreign: bool = False
    passport_number: OptionalText = Field(default=None, max_length=PASSENGER_DOCUMENT_MAX)
    passport_expires_on: date | None = None
    person_id: UUID | None = None
    passport_file_id: UUID | None = None
    is_minor: bool = False
    has_disability: bool = False
    needs_wheelchair: bool = False
    has_minor_permit: bool = False
    birth_record: OptionalText = Field(default=None, max_length=80)
    documents: list[PassengerDocumentBody] = Field(default_factory=list, max_length=12)
    travels_with_parents: bool | None = None
    notarized_permit: OptionalText = Field(default=None, max_length=80)
    disability_note: OptionalText = Field(default=None, max_length=200)
    traveled: bool | None = None
    alights_at: OptionalText = Field(default=None, max_length=10)
    boards_at: OptionalText = Field(default=None, max_length=10)
    leg: OptionalText = Field(default=None, max_length=10)


class ManifestBody(RequestModel):
    passengers: list[PassengerBody] = Field(max_length=MAX_PASSENGERS_PER_MANIFEST)


class PassengerRead(BaseModel):
    id: UUID
    full_name: str
    document: str
    nationality: str | None = None
    birth_date: date | None = None
    is_foreign: bool = False
    passport_number: str | None = None
    passport_expires_on: date | None = None
    person_id: UUID | None = None
    passport_file_id: UUID | None = None
    is_minor: bool = False
    has_disability: bool = False
    needs_wheelchair: bool = False
    has_minor_permit: bool = False
    birth_record: str | None = None
    documents: list[PassengerDocumentRead] = Field(default_factory=list)
    travels_with_parents: bool | None = None
    notarized_permit: str | None = None
    disability_note: str | None = None
    traveled: bool | None = None
    alights_at: str | None = None
    boards_at: str | None = None
    leg: str | None = None

    model_config = ConfigDict(from_attributes=True)


class PassengerOperationRead(BaseModel):
    id: UUID
    code: str
    date: date
    route: str
    status_code: str
    status_name: str
    status_is_final: bool

    model_config = ConfigDict(from_attributes=True)


class PassportRefRead(BaseModel):
    ticket_id: UUID
    file_id: UUID


class PassengerMatchRead(BaseModel):
    document: str
    full_name: str
    nationality: str | None = None
    passport: PassportRefRead | None = None
    documents: list[PassengerDocumentRead] = Field(default_factory=list)
    operations: list[PassengerOperationRead]

    model_config = ConfigDict(from_attributes=True)


class PassengerSearchRead(BaseModel):
    data: list[PassengerMatchRead]
