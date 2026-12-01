"""Uncontrolled airports need the INAC special permit, asked 24 hours ahead."""

from __future__ import annotations

from typing import Any

UNCONTROLLED = "uncontrolled"
CONTROLLED = "controlled"
PERMIT_FLAG = "inac_permit"
PERMIT_NUMBER = "inac_permit_number"


def uncontrolled_points(points: list[str], controls: dict[str, str | None]) -> list[str]:
    found: list[str] = []
    for code in points:
        key = code.strip().upper()
        mark = (controls.get(code) or controls.get(key) or "").strip().lower()
        if mark == UNCONTROLLED and key not in found:
            found.append(key)
    return found


def permit_problem(payload: dict[str, Any], uncontrolled: list[str]) -> str | None:
    if not uncontrolled:
        return None
    number = payload.get(PERMIT_NUMBER)
    number_text = number.strip() if isinstance(number, str) else ""
    if payload.get(PERMIT_FLAG) is True and number_text:
        return None
    places = ", ".join(uncontrolled)
    return (
        "La ruta usa un aeropuerto no controlado "
        f"({places}). Hace falta el permiso especial del INAC, "
        "pedido con 24 horas, y su número."
    )
