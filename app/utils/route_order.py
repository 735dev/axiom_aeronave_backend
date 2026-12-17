"""Origin, stops, destination and return must happen in that order.

A later point cannot fall on or before the previous one. Dates and hours are
optional at planning: a stop, destination or return without a stamp is skipped
until times are confirmed later. A clock without a day reuses the ticket date.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time
from typing import Any

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME = re.compile(r"^\d{2}:\d{2}$")

BEFORE = "Esa fecha queda antes del tramo anterior."
CLASH = "Esa fecha y hora coinciden con otro tramo del vuelo."
STOP_INCOMPLETE = "La escala {n} necesita fecha y hora, en el orden del vuelo."
DESTINATION_INCOMPLETE = "El destino necesita fecha y hora, después de la salida."
RETURN_INCOMPLETE = "El retorno necesita fecha y hora, después del destino."
ARRIVAL_INCOMPLETE = "Indica la fecha y la hora aproximada en que llegan."
SAME_RETURN = "El destino de la vuelta tiene que ser otro aeropuerto."
OVERNIGHT_BEFORE = "La fecha en el sitio queda antes de llegar al destino."
OVERNIGHT_ORDER = "La pernocta termina antes de empezar."
OVERNIGHT_OPEN = "La pernocta empieza antes de llegar al destino."


def parse_stops(value: object) -> list[dict[str, str]]:
    if not isinstance(value, str) or not value.strip():
        return []
    rows: list[dict[str, str]] = []
    for line in value.splitlines():
        trimmed = line.strip()
        if not trimmed:
            continue
        airport, *rest = trimmed.split()
        day = ""
        clock = ""
        for token in rest:
            if not day and _DATE.match(token):
                day = token
            elif not clock and _TIME.match(token):
                clock = token
        rows.append({"airport": airport, "date": day, "time": clock})
    return rows


def _day(value: object) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and _DATE.match(value):
        return date.fromisoformat(value)
    return None


def _minutes(value: object) -> int | None:
    if not isinstance(value, str) or not _TIME.match(value):
        return None
    return int(value[:2]) * 60 + int(value[3:])


def _point(
    field: str,
    day: date | None,
    minutes: int | None,
    fallback: date | None,
) -> tuple[str, date, int | None] | None:
    """A dated stamp on the route. A clock alone reuses the ticket day."""
    stamped = day or (fallback if minutes is not None else None)
    if stamped is None:
        return None
    return (field, stamped, minutes)


def route_order_problem(payload: dict[str, Any]) -> tuple[str, str] | None:
    """`(field, message)` when the route is out of order, else None."""
    origin_day = _day(payload.get("date"))
    points: list[tuple[str, date, int | None]] = []
    origin = _point("date", origin_day, _minutes(payload.get("departure_time")), None)
    if origin is not None:
        points.append(origin)
    for index, stop in enumerate(parse_stops(payload.get("stops")), start=1):
        if not stop["airport"]:
            continue
        day, minutes = _day(stop["date"]), _minutes(stop["time"])
        if day is None and minutes is None:
            continue
        stamped = _point("stops", day, minutes, origin_day)
        if stamped is None:
            continue
        points.append(stamped)
    destination_day = _day(payload.get("destination_date"))
    destination_minutes = _minutes(payload.get("destination_time"))
    destination = _point("destination_date", destination_day, destination_minutes, origin_day)
    if destination is not None:
        points.append(destination)
    return_day = _day(payload.get("return_date"))
    return_minutes = _minutes(payload.get("return_time"))
    returning = _point("return_date", return_day, return_minutes, origin_day)
    if returning is not None:
        points.append(returning)
    arrival_day = _day(payload.get("return_arrival_date"))
    arrival_minutes = _minutes(payload.get("return_arrival_time"))
    arrival_fallback = return_day or origin_day
    arrival = _point("return_arrival_date", arrival_day, arrival_minutes, arrival_fallback)
    if arrival is not None:
        points.append(arrival)
    destination_code = _text(payload.get("destination"))
    departs = _text(payload.get("return_origin")) or destination_code
    return_code = _text(payload.get("return_destination"))
    if departs and return_code and departs == return_code:
        return ("return_destination", SAME_RETURN)
    overnight = _day(payload.get("overnight_date"))
    stay_from = _day(payload.get("overnight_from")) or overnight
    stay_until = _day(payload.get("overnight_until")) or stay_from
    if stay_from is not None and stay_until is not None and stay_until < stay_from:
        return ("overnight_until", OVERNIGHT_ORDER)
    resolved_destination = destination_day or (origin_day if destination_minutes is not None else None)
    if stay_from is not None and resolved_destination is not None and stay_from < resolved_destination:
        field = "overnight_from" if _day(payload.get("overnight_from")) else "overnight_date"
        message = OVERNIGHT_OPEN if field == "overnight_from" else OVERNIGHT_BEFORE
        return (field, message)
    resolved_return = return_day or (origin_day if return_minutes is not None else None)
    if stay_until is not None and resolved_return is not None and resolved_return < stay_until:
        return ("return_date", BEFORE)
    previous: tuple[date, int | None] | None = None
    for field, day, minutes in points:
        if previous is not None:
            earlier_day, earlier_minutes = previous
            if day < earlier_day or (
                day == earlier_day
                and minutes is not None
                and earlier_minutes is not None
                and minutes < earlier_minutes
            ):
                return (field, BEFORE)
            if (
                day == earlier_day
                and minutes is not None
                and earlier_minutes is not None
                and minutes == earlier_minutes
            ):
                return (field, CLASH)
        previous = (day, minutes)
    return None


def flight_bounds(payload: dict[str, Any], zone: Any) -> tuple[datetime, datetime] | None:
    """Departure and the last known arrival, in the business zone."""
    start = _instant(payload.get("date"), payload.get("departure_time"), zone)
    if start is None:
        return None
    end = _instant(payload.get("return_arrival_date"), payload.get("return_arrival_time"), zone)
    if end is None:
        end = _instant(payload.get("return_date"), payload.get("return_time"), zone)
    if end is None:
        end = _instant(payload.get("destination_date"), payload.get("destination_time"), zone)
    stay = _day(payload.get("overnight_until")) or _day(payload.get("overnight_from")) or _day(
        payload.get("overnight_date")
    )
    if stay is not None:
        stay_end = datetime.combine(stay, time(23, 59), tzinfo=zone)
        if end is None or stay_end > end:
            end = stay_end
    if end is None or end < start:
        end = start
    return start, end


def flight_title(code: str, payload: dict[str, Any]) -> str:
    origin = _text(payload.get("origin"))
    destination = _text(payload.get("destination"))
    route = f"{origin} → {destination}" if origin or destination else ""
    title = f"Vuelo {code}" + (f" · {route}" if route else "")
    return title[:200]


def flight_notes(payload: dict[str, Any]) -> str | None:
    parts: list[str] = []
    captain = _text(payload.get("captain"))
    copilot = _text(payload.get("copilot"))
    if captain:
        parts.append(f"Responsable: {captain}")
    if copilot:
        parts.append(f"Copiloto: {copilot}")
    stops = [row["airport"] for row in parse_stops(payload.get("stops")) if row["airport"]]
    if stops:
        parts.append("Escalas: " + ", ".join(stops))
    return " · ".join(parts) or None


def _instant(day: object, clock: object, zone: Any) -> datetime | None:
    parsed = _day(day)
    if parsed is None:
        return None
    minutes = _minutes(clock)
    hour, minute = divmod(minutes, 60) if minutes is not None else (0, 0)
    return datetime.combine(parsed, time(hour, minute), tzinfo=zone)


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""
