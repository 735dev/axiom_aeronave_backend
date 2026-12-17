"""The signature of the authenticated user. The owner always comes from the token."""

from __future__ import annotations

import logging

from fastapi_basekit.aio.sqlalchemy.service.base import BaseService

from app.config.signature import SIGNATURE_MESSAGES
from app.exceptions.auth import AuthError
from app.models.access import AppUser
from app.repositories.user import UserRepository
from app.services.signature_store import (
    STORAGE_DOWN,
    SignatureArchiveError,
    signature_archive,
)
from app.utils.principal import current_principal
from app.utils.signature import SignatureProblem, parse_signature

logger = logging.getLogger(__name__)


class SignatureService(BaseService[AppUser]):
    repository: UserRepository

    async def current(self) -> str | None:
        principal = current_principal(self.request)
        stored = await self.repository.get_signature(principal.user_id)
        if not stored or stored.startswith("data:"):
            return stored
        try:
            async with signature_archive() as archive:
                return await archive.read(principal.user_id, stored)
        except SignatureArchiveError:
            raise AuthError("storage", STORAGE_DOWN) from None

    async def replace(self, raw: str | None) -> str | None:
        principal = current_principal(self.request)
        user = await self.repository.get_for_session(principal.user_id)
        if user is None:
            raise AuthError("invalid_token", "Tu sesión no es válida o expiró.")

        parsed = None
        if raw and raw.strip():
            try:
                parsed = parse_signature(raw.strip())
            except SignatureProblem as problem:
                raise AuthError(
                    "invalid_signature", SIGNATURE_MESSAGES[problem.code], field="signature_url"
                ) from None

        previous = await self.repository.get_signature(user.id)
        if parsed is None and not previous:
            return None
        try:
            async with signature_archive() as archive:
                if parsed is None:
                    await archive.drop(previous)
                    pointer = None
                    returned = None
                else:
                    pointer = await archive.put(user.id, parsed)
                    returned = parsed.data_url
                    if pointer == previous:
                        return returned
                await self.repository.set_signature(user, pointer)
                await self._audit(user, previous, pointer)
                if parsed is not None and previous and previous != pointer:
                    try:
                        await archive.drop(previous)
                    except SignatureArchiveError:
                        logger.warning("signature_previous_kept user=%s", user.id)
                return returned
        except SignatureArchiveError:
            raise AuthError("storage", STORAGE_DOWN) from None

    async def _audit(self, user: AppUser, previous: str | None, pointer: str | None) -> None:
        # The image itself never enters the trail: only the fact, who and when.
        if pointer:
            summary = f"{'Reemplazó' if previous else 'Cargó'} la firma de {user.full_name}"
        else:
            summary = f"Eliminó la firma de {user.full_name}"
        await self.repository.emit_sensitive(
            user,
            summary,
            "signature",
            "Firma digital",
            "registrada" if pointer else None,
            before="registrada" if previous else None,
        )
