"""Clients: created by Gerencia General and Administración."""

from __future__ import annotations

import re
from typing import Any

from app.exceptions.admin import AdminError
from app.models.client import Client
from app.repositories.client import ClientRepository
from app.services.base import ProjectService
from app.utils.passengers import fold_text
from app.utils.person_identity import client_document_key, prepare_client

# A new client may bring its own code. Blank means the next CL- number.
_CODE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,19}$")


def clean_client_code(raw: object) -> str | None:
    text = str(raw or "").strip().upper()
    if not text:
        return None
    if _CODE.fullmatch(text) is None:
        raise AdminError(
            "validation",
            "El código usa letras, números, punto, guion o guion bajo, hasta 20.",
            field="code",
        )
    return text


class ClientService(ProjectService[Client]):
    repository: ClientRepository
    filter_whitelist = frozenset({"is_active", "kind"})
    search_fields = ["code", "full_name", "document_number", "passport_number"]

    def _cleaned(self, data: dict[str, Any]) -> dict[str, Any]:
        name = " ".join(str(data.get("full_name") or "").split())
        if not name:
            raise AdminError("validation", "Indica el nombre del cliente.", field="full_name")
        problem, cleaned = prepare_client(
            kind=str(data.get("kind") or ""),
            document_type=str(data.get("document_type") or ""),
            document_number=str(data.get("document_number") or ""),
            passport_number=data.get("passport_number"),
        )
        if problem:
            raise AdminError("validation", problem, field="document_number")
        return {
            "full_name": name,
            "name_key": fold_text(name),
            "document_key": client_document_key(
                cleaned["document_type"], cleaned["document_number"]
            ),
            "is_foreign": bool(data.get("is_foreign")),
            **cleaned,
        }

    async def _unique(self, document_key: str, current: Client | None) -> None:
        found = await self.repository.by_document_key(document_key)
        if found is not None and (current is None or found.id != current.id):
            raise AdminError(
                "duplicate", "Ya existe un cliente con ese documento.", field="document_number"
            )

    async def create(self, payload, check_fields=None) -> Client:
        data = payload.model_dump() if hasattr(payload, "model_dump") else dict(payload)
        values = self._cleaned(data)
        await self._unique(values["document_key"], None)
        code = await self._code_for_new(data.get("code"))
        return await self.repository.create({**values, "code": code, "is_active": True})

    async def _code_for_new(self, raw: object) -> str:
        typed = clean_client_code(raw)
        if typed is None:
            return await self.repository.next_code()
        found = await self.repository.by_code(typed)
        if found is not None:
            raise AdminError("duplicate", "Ya existe un cliente con ese código.", field="code")
        await self.repository.cover_series(typed)
        return typed

    async def update(self, id, data) -> Client:  # noqa: A002
        current = await self.repository.get_scoped(id)
        if current is None:
            from fastapi_basekit.exceptions.api_exceptions import NotFoundException

            raise NotFoundException(message="Client no encontrado")
        body = data.model_dump(exclude_unset=True) if hasattr(data, "model_dump") else dict(data)
        if "code" in body:
            typed = clean_client_code(body.get("code"))
            if typed is not None and typed != current.code:
                raise AdminError("validation", "El código no se cambia.", field="code")
        merged = {
            "full_name": body.get("full_name", current.full_name),
            "kind": body.get("kind", current.kind),
            "document_type": body.get("document_type", current.document_type),
            "document_number": body.get("document_number", current.document_number),
            "passport_number": (
                body["passport_number"] if "passport_number" in body else current.passport_number
            ),
            "is_foreign": body["is_foreign"] if "is_foreign" in body else current.is_foreign,
        }
        values = self._cleaned(merged)
        if "is_active" in body and body["is_active"] is not None:
            values["is_active"] = body["is_active"]
        await self._unique(values["document_key"], current)
        return await self.repository.update(current.id, values)
