"""Service mix and the people a ticket must name. Meeting of 14 Dec 2026."""

from __future__ import annotations

from typing import Any

PEOPLE = frozenset({"passengers", "ambulance", "combined"})
CARGO = frozenset({"cargo", "cargo_mail", "combined"})

NEED_PEOPLE = (
    "Este servicio lleva personas. Indica el nombre y el documento de cada una "
    "antes de crear el ticket."
)
MIXED_LOAD = "Personas y carga solo van juntas en RAV 91. En RAV 135 van en vuelos separados."
MIXED_DANGEROUS = "Con mercancía peligrosa, las personas y la carga no van en el mismo vuelo."
PRIVATE_REGIME = "rav_91"


def service_codes(value: object) -> list[str]:
    if isinstance(value, list):
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def carries_people(payload: dict[str, Any] | None) -> bool:
    return bool(set(service_codes((payload or {}).get("service_type"))) & PEOPLE)


def _mixed_load_problem(data: dict[str, Any]) -> str | None:
    """RAV 91 lets people and cargo share the flight unless the cargo is dangerous."""
    if data.get("regime") != PRIVATE_REGIME:
        return MIXED_LOAD
    if data.get("dangerous_goods") not in (None, "", False, "false"):
        return MIXED_DANGEROUS
    return None


def service_problem(
    payload: dict[str, Any] | None, passenger_count: int | None = None
) -> tuple[str, str] | None:
    """`(field, message)` when the load cannot share the flight or nobody is named."""
    data = payload or {}
    codes = set(service_codes(data.get("service_type")))
    if (codes & PEOPLE) and (codes & CARGO):
        mixed = _mixed_load_problem(data)
        if mixed:
            return ("service_type", mixed)
    if passenger_count is not None and (codes & PEOPLE) and passenger_count < 1:
        return ("service_type", NEED_PEOPLE)
    return None
