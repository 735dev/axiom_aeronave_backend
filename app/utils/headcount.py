"""Headcount on an operation is the sum of the three age groups.

The single `passengers` number stays for the 19-seat rule. The form no longer
asks for it: adults, minors and seniors are what the person writes.
"""

from __future__ import annotations

from typing import Any

COUNT_KEYS = ("passengers_adults", "passengers_minors", "passengers_seniors")


def _number(value: Any) -> int | None:
    if isinstance(value, bool) or value is None or value == "":
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def stamp_headcount(fields: Any, payload: dict[str, Any]) -> None:
    """Write `passengers` when at least one age group was filled. Leave it when none were."""
    keys = {getattr(field, "key", None) for field in fields}
    if "passengers" not in keys or not any(key in keys for key in COUNT_KEYS):
        return
    total = 0
    seen = False
    for key in COUNT_KEYS:
        number = _number(payload.get(key))
        if number is None:
            continue
        seen = True
        total += number
    if seen:
        payload["passengers"] = total


def manifest_size_issue(payload: dict[str, Any] | None, count: int) -> str | None:
    """The named manifest has to be the people that were selected, one record each."""
    expected = _number((payload or {}).get("passengers"))
    if expected is None or count == expected:
        return None
    if expected == 1:
        return (
            "Seleccionaste 1 persona. Deben existir los datos de esa persona. "
            f"Ahora hay {count}."
        )
    return (
        f"Seleccionaste {expected} personas. Deben existir los datos de esas {expected}. "
        f"Ahora hay {count}."
    )


