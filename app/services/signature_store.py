"""The profile signature image lives in Blackbox. Postgres keeps only `bb:{document_id}`.

A presigned URL lasts about five minutes, so it is never stored. The bytes copied onto a
decision are read at sign time; a later change of the profile does not rewrite that copy.
"""

from __future__ import annotations

import base64
import hashlib
import logging
from contextlib import asynccontextmanager
from uuid import UUID

from app.config.settings import get_settings
from app.config.signature import JPEG_MAGIC, PNG_MAGIC, SIGNATURE_MAX_BYTES
from app.integrations.blackbox.client import BlackboxClient
from app.integrations.blackbox.errors import BlackboxError, BlackboxNotFoundError
from app.integrations.blackbox.factory import build_client
from app.utils.signature import ParsedSignature, SignatureProblem, parse_signature

logger = logging.getLogger(__name__)

STORAGE_DOWN = "El archivo documental no está disponible ahora. Inténtalo de nuevo en unos minutos."
POINTER_PREFIX = "bb:"
_DOCUMENT_TYPE = "firma"


class SignatureArchiveError(Exception):
    """Blackbox could not store, read or delete the signature. The caller fails closed."""


class SignatureArchive:
    def __init__(self, client: BlackboxClient):
        self._client = client

    async def put(self, user_id: UUID, parsed: ParsedSignature) -> str:
        content = _bytes_of(parsed)
        filename = "firma.jpg" if parsed.mime == "image/jpeg" else "firma.png"
        digest = hashlib.sha256(content).hexdigest()
        try:
            stored = await self._client.upload_document(
                content,
                filename,
                _folder(user_id),
                _DOCUMENT_TYPE,
                f"firma.{user_id}.{digest}",
            )
        except BlackboxError as exc:
            logger.warning("signature_upload_failed codigo=%s", exc.codigo)
            raise SignatureArchiveError("upload") from None
        return f"{POINTER_PREFIX}{stored.id}"

    async def read(self, user_id: UUID, stored: str) -> str:
        if stored.startswith("data:"):
            return stored
        document_id = _document_id(stored)
        if document_id is None:
            raise SignatureArchiveError("pointer")
        try:
            listed = await self._client.list_documents(_folder(user_id))
            found = next((item for item in listed if item.id == document_id), None)
            if found is None:
                raise SignatureArchiveError("missing")
            content = await self._client.download_presigned(found.url)
        except SignatureArchiveError:
            raise
        except BlackboxError as exc:
            logger.warning("signature_read_failed codigo=%s", exc.codigo)
            raise SignatureArchiveError("read") from None
        if len(content) > SIGNATURE_MAX_BYTES:
            raise SignatureArchiveError("size")
        try:
            return parse_signature(_data_url(content)).data_url
        except SignatureProblem:
            raise SignatureArchiveError("content") from None

    async def drop(self, stored: str | None) -> None:
        """Delete an archived signature. A legacy data URL has nothing to delete.
        A document that is already gone counts as deleted. Any other failure is raised
        so the profile row can stay unchanged."""
        if not stored or stored.startswith("data:"):
            return
        document_id = _document_id(stored)
        if document_id is None:
            raise SignatureArchiveError("pointer")
        try:
            await self._client.delete_document(document_id)
        except BlackboxNotFoundError:
            return
        except BlackboxError as exc:
            logger.warning("signature_delete_failed codigo=%s", exc.codigo)
            raise SignatureArchiveError("delete") from None


@asynccontextmanager
async def signature_archive():
    client = build_client(get_settings())
    if client is None:
        raise SignatureArchiveError("unconfigured")
    try:
        yield SignatureArchive(client)
    finally:
        await client.aclose()


async def read_for_seal(user_id: UUID, stored: str | None) -> str | None:
    """The image bytes to freeze on a decision. A pointer is resolved now; a data URL
    (already a frozen copy, or a legacy profile row) is returned as it is."""
    if not stored:
        return None
    if stored.startswith("data:"):
        return stored
    async with signature_archive() as archive:
        return await archive.read(user_id, stored)


def _folder(user_id: UUID) -> str:
    return f"firma-{user_id}"


def _document_id(stored: str) -> str | None:
    if not stored.startswith(POINTER_PREFIX):
        return None
    try:
        return str(UUID(stored[len(POINTER_PREFIX) :]))
    except ValueError:
        return None


def _bytes_of(parsed: ParsedSignature) -> bytes:
    payload = parsed.data_url.split(",", 1)[1]
    return base64.b64decode(payload)


def _data_url(content: bytes) -> str:
    if content.startswith(PNG_MAGIC):
        mime = "image/png"
    elif content.startswith(JPEG_MAGIC):
        mime = "image/jpeg"
    else:
        raise SignatureArchiveError("content")
    return f"data:{mime};base64,{base64.b64encode(content).decode('ascii')}"
