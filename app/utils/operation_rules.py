"""Operation rules: regime, permits, the return airport, and the flight date.

Messages are for the person filling the form. An uncontrolled airport is not one of
these blocks: that case is a warning (see `apply_uncontrolled_hit`).
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from app.utils.airport_control import uncontrolled_points
from app.utils.operation_scope import route_points
from app.utils.service_rules import service_codes

CARACAS = ZoneInfo("America/Caracas")

ANIMAL_PERMIT_FIELD = "animal_permit"
INAC_ATTACHMENT_FIELD = "inac_permit_file"
INAC_CHILD_FIELD = "approval"
INAC_CHILD_TYPE = "inac_permit"

UNCONTROLLED_RULE_ID = "uncontrolled-airport"
UNCONTROLLED_MESSAGE = "Aeropuerto no controlado"

PAST_DATE = "La fecha de la operación no puede ser anterior a hoy."
REGIME_MISMATCH = "Ese servicio no corresponde a este régimen."
RETURN_AIRPORT = (
    "El aeropuerto de vuelta solo se indica en un vuelo RAV 91 de ida y vuelta."
)
ANIMAL_PERMIT = "Animales vivos exigen exactamente un permiso archivado."
INAC_ATTACHMENT = "El permiso INAC exige un adjunto distinto del permiso de animales."

_EXTRA_POINTS = ("return_origin", "return_destination", "return_airport")


def caracas_today(now: datetime | None = None) -> date:
    """Calendar day in America/Caracas. A naive instant is read as UTC."""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(CARACAS).date()


def operation_points(payload: dict[str, Any] | None) -> list[str]:
    """Airports of the route, including the return leg when it names one."""
    data = payload or {}
    points = list(route_points(data))
    for key in _EXTRA_POINTS:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            points.append(value.strip())
    return points


def regimes_declared(extra: str | None) -> frozenset[str] | None:
    """Regimes in a catalog `extra` JSON, or None when the item does not say."""
    if not extra or not str(extra).lstrip().startswith("{"):
        return None
    try:
        data = json.loads(extra)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    raw = data.get("regimes")
    if not isinstance(raw, list):
        return None
    codes = frozenset(str(item).strip() for item in raw if str(item).strip())
    return codes or None


def _marked(value: object, code: str) -> bool:
    if isinstance(value, list):
        return code in value
    return isinstance(value, str) and value.strip() == code


def _day(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if len(text) < 10:
            return None
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def past_operation_date(payload: dict[str, Any] | None, today: date) -> tuple[str, str] | None:
    """`(field, message)` when the operation date is before today in Caracas. Today is allowed."""
    day = _day((payload or {}).get("date"))
    if day is None or day >= today:
        return None
    return ("date", PAST_DATE)


def regime_service_problem(
    payload: dict[str, Any] | None, extras: dict[str, str | None]
) -> tuple[str, str] | None:
    """Reject a service the catalog does not list for this regime.

    An item with no `regimes` in its extra applies to every regime. An operation
    with no regime yet is not filtered.
    """
    data = payload or {}
    regime = str(data.get("regime") or "").strip()
    if not regime:
        return None
    for code in service_codes(data.get("service_type")):
        allowed = regimes_declared(extras.get(code))
        if allowed is not None and regime not in allowed:
            return ("service_type", REGIME_MISMATCH)
    return None


def return_airport_problem(payload: dict[str, Any] | None) -> tuple[str, str] | None:
    """A return airport is optional, and only on a RAV 91 round trip. It may be another one."""
    data = payload or {}
    airport = data.get("return_airport")
    if not isinstance(airport, str) or not airport.strip():
        return None
    regime = str(data.get("regime") or "").strip()
    if regime == "rav_91" and _marked(data.get("service_condition"), "round_trip"):
        return None
    return ("return_airport", RETURN_AIRPORT)


def document_problem(
    payload: dict[str, Any] | None,
    *,
    animal_files: int,
    inac_files: int,
    child_inac: bool,
) -> tuple[str, str] | None:
    """Live animals need exactly one permit. INAC needs a different attachment."""
    data = payload or {}
    if "live_animals" in set(service_codes(data.get("service_type"))) and animal_files != 1:
        return (ANIMAL_PERMIT_FIELD, ANIMAL_PERMIT)
    if (data.get("inac_permit") is True or child_inac) and inac_files < 1:
        return (INAC_ATTACHMENT_FIELD, INAC_ATTACHMENT)
    return None


def apply_uncontrolled_hit(
    hits: list[dict[str, Any]],
    new_hits: list[dict[str, Any]],
    previous: list[dict[str, Any]],
    warned: bool,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep a single warning while the route uses an uncontrolled airport. It does not block."""
    kept_hits = [hit for hit in hits if hit.get("rule_id") != UNCONTROLLED_RULE_ID]
    kept_new = [hit for hit in new_hits if hit.get("rule_id") != UNCONTROLLED_RULE_ID]
    if not warned:
        return kept_hits, kept_new
    existing = next(
        (dict(hit) for hit in previous if hit.get("rule_id") == UNCONTROLLED_RULE_ID), None
    )
    if existing is None:
        existing = {
            "rule_id": UNCONTROLLED_RULE_ID,
            "rule_name": UNCONTROLLED_MESSAGE,
            "action": "warn",
            "message": UNCONTROLLED_MESSAGE,
            "at": (now or datetime.now(timezone.utc)).isoformat(),
        }
        kept_new.append(existing)
    kept_hits.append(existing)
    return kept_hits, kept_new


def route_is_uncontrolled(payload: dict[str, Any] | None, controls: dict[str, str | None]) -> bool:
    return bool(uncontrolled_points(operation_points(payload), controls))
