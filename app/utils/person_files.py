"""Files of a person. The bytes stay on disk; the person row keeps the stored name."""

from __future__ import annotations

import re
from pathlib import Path
from uuid import UUID, uuid4

from app.exceptions.admin import AdminError

MAX_BYTES = 8 * 1024 * 1024
ALLOWED = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}
ROOT = Path("uploads/persons")
_NAME = re.compile(r"^[0-9a-f]{32}\.[a-z0-9]{1,5}$")


def store_person_file(person_id: UUID, filename: str | None, content: bytes) -> str:
    if len(content) > MAX_BYTES:
        raise AdminError("validation", "El archivo supera 8 MB.", field="file")
    if not content:
        raise AdminError("validation", "El archivo está vacío.", field="file")
    suffix = Path(filename or "").suffix.lower()
    if suffix not in ALLOWED:
        raise AdminError(
            "validation",
            "Adjunta un PDF o una imagen (jpg, png, webp).",
            field="file",
        )
    stored = f"{uuid4().hex}{suffix}"
    folder = ROOT / str(person_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / stored).write_bytes(content)
    return stored


def person_file_path(person_id: UUID, stored: str) -> Path:
    if not _NAME.match(stored):
        raise AdminError("validation", "Ese archivo no existe.", field="file")
    path = ROOT / str(person_id) / stored
    if not path.is_file():
        raise AdminError("validation", "Ese archivo no existe.", field="file")
    return path
