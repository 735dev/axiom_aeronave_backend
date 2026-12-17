"""Service mix and the people a ticket must name. Meeting of 14 Dec 2026."""

from __future__ import annotations

from typing import Any

PEOPLE = frozenset({"passengers", "ambulance", "combined"})
CARGO = frozenset({"cargo", "cargo_mail", "combined"})

NEED_PEOPLE = (
    "Este servicio lleva personas. Indica el nombre y el documento de cada una "
    "antes de crear el ticket."
)
MIXED_LOAD = "Personas y carga no van en el mismo vuelo."


def service_codes(value: object) -> list[str]:
    if isinstance(value, list):
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def carries_people(payload: dict[str, Any] | None) -> bool:
    return bool(set(service_codes((payload or {}).get("service_type"))) & PEOPLE)


def service_problem(
    payload: dict[str, Any] | None, passenger_count: int | None = None
) -> tuple[str, str] | None:
    """`(field, message)` when a service that carries people has nobody named."""
    data = payload or {}
    codes = set(service_codes(data.get("service_type")))
    if (codes & PEOPLE) and (codes & CARGO):
        return ("service_type", MIXED_LOAD)
    if passenger_count is not None and (codes & PEOPLE) and passenger_count < 1:
        return ("service_type", NEED_PEOPLE)
    return None
