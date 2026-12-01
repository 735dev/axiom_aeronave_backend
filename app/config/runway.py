"""Airports a tail cannot use. The 30 Nov 2026 room named two for the King.

Paramillo is SVPM. It was not on the 17 Nov OACI sheet. Anaco is SVAN, which was.
Vivian still owed the written list of every airport the King cannot use. Only these
two are enforced.
"""

from __future__ import annotations

RUNWAY_BLOCKS: dict[str, frozenset[str]] = {
    "YV2822": frozenset({"SVPM", "SVAN"}),
}

RUNWAY_NAMES = {
    "SVPM": "Paramillo",
    "SVAN": "Anaco",
}


def blocked_airport(aircraft: str | None, points: list[str]) -> str | None:
    """First route point this tail cannot use, or none."""
    if not aircraft:
        return None
    banned = RUNWAY_BLOCKS.get(aircraft.strip().upper())
    if not banned:
        return None
    for point in points:
        code = point.strip().upper()
        if code in banned:
            return code
    return None


def runway_message(aircraft: str, airport: str) -> str:
    place = RUNWAY_NAMES.get(airport, airport)
    return f"{aircraft} no opera en {place} ({airport}): la pista no da para esa aeronave."
