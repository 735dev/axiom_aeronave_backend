"""People who belong to a client. Operaciones can see and maintain this directory."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi_basekit.exceptions.api_exceptions import NotFoundException

from app.exceptions.admin import AdminError
from app.models.client import Person
from app.repositories.client import ClientRepository, PersonRepository
from app.services.base import ProjectService
from app.utils.passengers import fold_text
from app.utils.person_identity import (
    ADULT_FROM_AGE,
    clean_flight_status,
    completed_years,
    compose_documents,
    directory_issue,
    disability_issue,
    disability_note_for,
    document_of,
    keep_document_files,
    person_document_key,
)


class PersonService(ProjectService[Person]):
    repository: PersonRepository
    clients: ClientRepository
    filter_whitelist = frozenset({"is_active", "client_id", "is_foreign"})
    search_fields = ["full_name", "document", "passport_number", "nationality"]

    def get_schema_context(self) -> dict[str, Any] | None:
        return None

    async def _client(self, client_id: UUID):
        client = await self.clients.get(client_id)
        if client is None or not client.is_active:
            raise AdminError(
                "validation", "El cliente no existe o está inactivo.", field="client_id"
            )
        return client

    def _values(self, data: dict[str, Any]) -> dict[str, Any]:
        name = " ".join(str(data.get("full_name") or "").split())
        document = str(data.get("document") or "").strip()
        passport = str(data.get("passport_number") or "").strip() or None
        raw_documents = data.get("documents") or []
        dumped = [
            item.model_dump() if hasattr(item, "model_dump") else item for item in raw_documents
        ]
        doc_problem, documents = compose_documents(
            document=document,
            passport_number=passport,
            birth_record=data.get("birth_record"),
            notarized_permit=data.get("notarized_permit"),
            documents=dumped,
        )
        if doc_problem:
            raise AdminError("validation", doc_problem, field="documents")
        document = document or (document_of(documents, "cedula") or "")
        passport = passport or document_of(documents, "passport")
        birth_record = (str(data.get("birth_record") or "").strip() or None) or document_of(
            documents, "birth_record"
        )
        notarized = (str(data.get("notarized_permit") or "").strip() or None) or document_of(
            documents, "notarized_permit"
        )
        born = data.get("birth_date")
        minor = born is not None and completed_years(born, date.today()) < ADULT_FROM_AGE
        if not minor:
            travels = None
            notarized = None
            documents = [item for item in documents if item["kind"] != "notarized_permit"]
        else:
            travels = data.get("travels_with_parents")
        has_disability = bool(data.get("has_disability"))
        note = disability_note_for(has_disability, data.get("disability_note"))
        problem = directory_issue(
            full_name=name,
            nationality=data.get("nationality"),
            birth_date=born,
            is_foreign=bool(data.get("is_foreign")),
            document=document,
            passport_number=passport,
            passport_expires_on=data.get("passport_expires_on"),
            birth_record=birth_record,
            travels_with_parents=travels,
            notarized_permit=notarized,
        )
        if problem:
            raise AdminError("validation", problem, field="full_name")
        marked = disability_issue(has_disability, note)
        if marked:
            raise AdminError("validation", marked, field="disability_note")
        status_problem, flight_status = clean_flight_status(
            None if data.get("flight_status") is None else str(data.get("flight_status"))
        )
        if status_problem:
            raise AdminError("validation", status_problem, field="flight_status")
        key = person_document_key(document, passport, birth_record)
        return {
            "full_name": name,
            "nationality": str(data["nationality"]).strip(),
            "birth_date": born,
            "is_foreign": bool(data.get("is_foreign")),
            "document": document,
            "passport_number": passport,
            "passport_expires_on": data.get("passport_expires_on"),
            "birth_record": birth_record,
            "documents": documents,
            "travels_with_parents": travels,
            "notarized_permit": notarized,
            "has_disability": has_disability,
            "disability_note": note,
            "flight_status": flight_status,
            "name_key": fold_text(name),
            "document_key": key,
        }

    async def _unique(self, client_id: UUID, document_key: str, current: Person | None) -> None:
        found = await self.repository.by_document_key(client_id, document_key)
        if found is not None and (current is None or found.id != current.id):
            raise AdminError(
                "duplicate",
                "Ese cliente ya tiene una persona con ese documento.",
                field="document",
            )

    async def create(self, payload, check_fields=None) -> Person:
        data = payload.model_dump() if hasattr(payload, "model_dump") else dict(payload)
        client = await self._client(data["client_id"])
        values = self._values(data)
        await self._unique(client.id, values["document_key"], None)
        created = await self.repository.create(
            {**values, "client_id": client.id, "is_active": bool(data.get("is_active", True))}
        )
        return created

    async def update(self, id, data) -> Person:  # noqa: A002
        current = await self.repository.get_scoped(id)
        if current is None:
            raise NotFoundException(message="Person no encontrado")
        body = data.model_dump(exclude_unset=True) if hasattr(data, "model_dump") else dict(data)
        merged = {
            "full_name": body.get("full_name", current.full_name),
            "nationality": body.get("nationality", current.nationality),
            "birth_date": body.get("birth_date", current.birth_date),
            "is_foreign": body.get("is_foreign", current.is_foreign),
            "document": body.get("document", current.document),
            "passport_number": (
                body["passport_number"] if "passport_number" in body else current.passport_number
            ),
            "passport_expires_on": (
                body["passport_expires_on"]
                if "passport_expires_on" in body
                else current.passport_expires_on
            ),
            "birth_record": (
                body["birth_record"] if "birth_record" in body else current.birth_record
            ),
            "documents": body["documents"] if "documents" in body else current.documents,
            "travels_with_parents": (
                body["travels_with_parents"]
                if "travels_with_parents" in body
                else current.travels_with_parents
            ),
            "notarized_permit": (
                body["notarized_permit"] if "notarized_permit" in body else current.notarized_permit
            ),
            "has_disability": (
                body["has_disability"] if "has_disability" in body else current.has_disability
            ),
            "disability_note": (
                body["disability_note"] if "disability_note" in body else current.disability_note
            ),
            "flight_status": (
                body["flight_status"] if "flight_status" in body else current.flight_status
            ),
        }
        values = self._values(merged)
        values["documents"] = keep_document_files(values["documents"], current.documents)
        if "is_active" in body and body["is_active"] is not None:
            values["is_active"] = body["is_active"]
        await self._unique(current.client_id, values["document_key"], current)
        return await self.repository.update(current.id, values)

    async def attach_file(
        self, person_id: UUID, kind: str, filename: str | None, content: bytes
    ) -> Person:
        """Archive one document and keep its stored name on the person."""
        from app.utils.person_files import store_person_file
        from app.utils.person_identity import DOCUMENT_KINDS

        current = await self.repository.get_scoped(person_id)
        if current is None:
            raise NotFoundException(message="Person no encontrado")
        if kind not in DOCUMENT_KINDS:
            raise AdminError("validation", "El tipo de documento no es válido.", field="kind")
        stored = store_person_file(current.id, filename, content)
        original = Path(filename or stored).name[:80]
        official = {
            "cedula": current.document,
            "passport": current.passport_number,
            "birth_record": current.birth_record,
            "notarized_permit": current.notarized_permit,
        }.get(kind)
        number = (str(official).strip() if official else "") or original
        docs = [
            item
            for item in list(current.documents or [])
            if item.get("kind") != kind or kind == "other"
        ]
        docs.append({"kind": kind, "number": number[:80], "file_name": stored})
        body = {
            "full_name": current.full_name,
            "nationality": current.nationality,
            "birth_date": current.birth_date,
            "is_foreign": current.is_foreign,
            "document": current.document,
            "passport_number": current.passport_number,
            "passport_expires_on": current.passport_expires_on,
            "birth_record": original if kind == "birth_record" else current.birth_record,
            "documents": docs,
            "travels_with_parents": current.travels_with_parents,
            "notarized_permit": (
                original if kind == "notarized_permit" else current.notarized_permit
            ),
            "has_disability": current.has_disability,
            "disability_note": current.disability_note,
            "flight_status": current.flight_status,
        }
        values = self._values(body)
        return await self.repository.update(current.id, values)
