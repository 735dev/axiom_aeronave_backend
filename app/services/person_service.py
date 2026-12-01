"""People who belong to a client. Operaciones can see and maintain this directory."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi_basekit.exceptions.api_exceptions import NotFoundException

from app.exceptions.admin import AdminError
from app.models.client import Person
from app.repositories.client import ClientRepository, PersonRepository
from app.services.base import ProjectService
from app.utils.passengers import fold_text
from app.utils.person_identity import directory_issue, person_document_key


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
            raise AdminError("validation", "El cliente no existe o está inactivo.", field="client_id")
        return client

    def _values(self, data: dict[str, Any]) -> dict[str, Any]:
        name = " ".join(str(data.get("full_name") or "").split())
        document = str(data.get("document") or "").strip()
        passport = (data.get("passport_number") or "")
        passport = str(passport).strip() or None
        problem = directory_issue(
            full_name=name,
            nationality=data.get("nationality"),
            birth_date=data.get("birth_date"),
            is_foreign=bool(data.get("is_foreign")),
            document=document,
            passport_number=passport,
            passport_expires_on=data.get("passport_expires_on"),
        )
        if problem:
            raise AdminError("validation", problem, field="full_name")
        key = person_document_key(document, passport)
        return {
            "full_name": name,
            "nationality": str(data["nationality"]).strip(),
            "birth_date": data["birth_date"],
            "is_foreign": bool(data.get("is_foreign")),
            "document": document,
            "passport_number": passport,
            "passport_expires_on": data.get("passport_expires_on"),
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
            {**values, "client_id": client.id, "is_active": True}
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
            "passport_number": body["passport_number"]
            if "passport_number" in body
            else current.passport_number,
            "passport_expires_on": body["passport_expires_on"]
            if "passport_expires_on" in body
            else current.passport_expires_on,
        }
        values = self._values(merged)
        if "is_active" in body and body["is_active"] is not None:
            values["is_active"] = body["is_active"]
        await self._unique(current.client_id, values["document_key"], current)
        return await self.repository.update(current.id, values)
