"""Passenger seats on an aircraft sheet, against the people on one operation.

The first number of the sheet's `pax` is the passenger limit. On the 17 Nov
sheets that is 8 for the King (`8 + 1 en el compartimento de carga`: the cargo
seat is not a passenger seat) and 6 for the Cheyenne (`6 + 2 de los pilotos`).
A sheet with no number does not invent a limit.
"""

from __future__ import annotations

import json
import re

_LEADING = re.compile(r"\d+")


def seat_limit(extra: str | None) -> int | None:
    if not extra or not str(extra).lstrip().startswith("{"):
        return None
    try:
        data = json.loads(extra)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    text = data.get("pax")
    if isinstance(text, int) and not isinstance(text, bool) and text > 0:
        return text
    if not isinstance(text, str):
        return None
    match = _LEADING.search(text.strip())
    if match is None:
        return None
    value = int(match.group())
    return value if value > 0 else None


def seat_message(aircraft: str, count: int, limit: int, *, manifest: bool = False) -> str:
    where = "El manifiesto lleva" if manifest else "Esta operación lleva"
    return f"{aircraft} admite {limit} pasajeros. {where} {count}."
