"""One tail cannot fly twice at once, and one person cannot be on two tails at once."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


def departure_slot(value: object) -> str | None:
    """`09:30` and `9:30` are the same hour. Anything else is not a slot."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) == 4 and text[1] == ":":
        text = f"0{text}"
    if len(text) != 5 or text[2] != ":":
        return None
    hour, minute = text.split(":")
    if not (hour.isdigit() and minute.isdigit()):
        return None
    if int(hour) > 23 or int(minute) > 59:
        return None
    return text


def reservation_message(aircraft: str, day: str, hour: str, other_code: str) -> str:
    return occupied_message(aircraft, other_code, {"date": day, "departure_time": hour})


def _stamp(day: object, clock: object) -> datetime | None:
    if not isinstance(day, str) or not day.strip():
        return None
    slot = departure_slot(clock)
    if slot is None:
        return None
    try:
        parsed = datetime.strptime(f"{day.strip()} {slot}", "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    return parsed


def occupation(payload: dict[str, Any] | None) -> tuple[datetime, datetime] | None:
    """When the aircraft is in use. Without an arrival, only that departure minute counts."""
    data = payload or {}
    start = _stamp(data.get("date"), data.get("departure_time"))
    if start is None:
        return None
    end = _stamp(data.get("return_date"), data.get("return_time"))
    if end is None:
        end = _stamp(data.get("destination_date"), data.get("destination_time"))
    if end is None or end <= start:
        end = start + timedelta(minutes=1)
    return start, end


def overlaps(left: tuple[datetime, datetime], right: tuple[datetime, datetime]) -> bool:
    return left[0] < right[1] and right[0] < left[1]


def schedule_label(payload: dict[str, Any] | None) -> str:
    data = payload or {}
    day = data.get("date")
    hour = departure_slot(data.get("departure_time"))
    day_text = day.strip() if isinstance(day, str) else ""
    if day_text and hour:
        return f"{day_text} a las {hour}"
    return day_text or hour or ""


def occupied_message(aircraft: str, other_code: str, payload: dict[str, Any] | None) -> str:
    when = schedule_label(payload)
    moment = f" el {when}" if when else ""
    return (
        f"{aircraft} está ocupado{moment} ({other_code}). "
        "No se puede crear el vuelo mientras esa matrícula esté ocupada."
    )


def passenger_busy_message(
    name: str, aircraft: str, other_code: str, payload: dict[str, Any] | None
) -> str:
    where = aircraft or "otro avión"
    when = schedule_label(payload)
    moment = f" el {when}" if when else ""
    return (
        f"{name} ya viaja en {where}{moment} ({other_code}). "
        "No puede ir en dos aviones a la misma hora."
    )
