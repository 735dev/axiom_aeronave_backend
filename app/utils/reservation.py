"""One tail cannot fly twice at once, and one person cannot be on two tails at once."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.utils.route_order import parse_stops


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


def _clock(value: object, default: str) -> str:
    if isinstance(value, str) and departure_slot(value):
        return departure_slot(value) or default
    return default


def stay_end(data: dict[str, Any]) -> datetime | None:
    """Last minute the aircraft is held for the overnight stay."""
    until = data.get("overnight_until")
    if isinstance(until, str) and until.strip():
        return _stamp(until, _clock(data.get("overnight_until_time"), "23:59"))
    started = data.get("overnight_from")
    if isinstance(started, str) and started.strip():
        return _stamp(started, _clock(data.get("overnight_from_time"), "23:59"))
    legacy = data.get("overnight_date")
    if isinstance(legacy, str) and legacy.strip():
        return _stamp(legacy, "23:59")
    return None


def _latest_stop(data: dict[str, Any], position: str | None = None) -> datetime | None:
    fallback = {
        "outbound": data.get("date"),
        "after_destination": data.get("destination_date") or data.get("date"),
        "return": data.get("return_date") or data.get("date"),
        "after_return": data.get("return_arrival_date")
        or data.get("return_date")
        or data.get("date"),
    }
    times = []
    for stop in parse_stops(data.get("stops")):
        if position is not None and stop["position"] != position:
            continue
        day = stop["date"] or fallback[stop["position"]]
        times.extend(
            [_stamp(day, stop["time"]), _stamp(stop["departureDate"] or day, stop["departureTime"])]
        )
    return max((stamp for stamp in times if stamp is not None), default=None)


def occupation(payload: dict[str, Any] | None) -> tuple[datetime, datetime] | None:
    """The person's trip, from departure through the last known point.

    Without an arrival, only that departure minute counts. A new overnight range
    holds the person until the stay ends. The aircraft itself can be free in the
    gap: that split lives in `aircraft_spans`.
    """
    data = payload or {}
    start = _stamp(data.get("date"), data.get("departure_time"))
    if start is None:
        return None
    end = _return_end(data)
    if end is None:
        end = _stamp(data.get("destination_date"), data.get("destination_time"))
    stay = stay_end(data)
    last_stop = _latest_stop(data)
    if stay is not None and (end is None or stay > end):
        end = stay
    if last_stop is not None and (end is None or last_stop > end):
        end = last_stop
    if end is None or end <= start:
        end = start + timedelta(minutes=1)
    return start, end


def _merge(spans: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    ordered = sorted(spans)
    merged: list[tuple[datetime, datetime]] = []
    for start, end in ordered:
        if end <= start:
            end = start + timedelta(minutes=1)
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
    return merged


def aircraft_spans(payload: dict[str, Any] | None) -> list[tuple[datetime, datetime]]:
    """When this tail cannot take another flight.

    A pernocta with a start and an end blocks only that window. Between the
    arrival and that start the tail is free, unless the client paid exclusivity
    or the ticket still has only the older single stay date.
    """
    data = payload or {}
    start = _stamp(data.get("date"), data.get("departure_time"))
    if start is None:
        return []
    arrival = _stamp(data.get("destination_date"), data.get("destination_time"))
    if arrival is None or arrival <= start:
        arrival = start + timedelta(minutes=1)
    outbound_stop = _latest_stop(data, "outbound")
    if outbound_stop is not None and outbound_stop > arrival:
        arrival = outbound_stop
    departing = _stamp(data.get("return_date"), data.get("return_time"))
    landing = _stamp(data.get("return_arrival_date"), data.get("return_arrival_time"))
    returning = (
        landing if landing is not None and (departing is None or landing > departing) else departing
    )
    has_range = isinstance(data.get("overnight_from"), str) and bool(
        data.get("overnight_from").strip()
    )
    exclusive = data.get("exclusive_hold") is True
    if not has_range or exclusive:
        end = stay_end(data) or returning or arrival
        if returning is not None and returning > end:
            end = returning
        last_stop = _latest_stop(data)
        if last_stop is not None and last_stop > end:
            end = last_stop
        if end <= start:
            end = start + timedelta(minutes=1)
        return [(start, end)]
    spans = [(start, arrival)]
    after_destination = _latest_stop(data, "after_destination")
    if after_destination is not None and after_destination > arrival:
        spans.append((arrival, after_destination))
    opened = _stamp(data.get("overnight_from"), _clock(data.get("overnight_from_time"), "00:00"))
    closed = stay_end(data)
    if opened is not None and closed is not None and closed > opened:
        spans.append((opened, closed))
    if departing is not None and landing is not None and landing > departing and departing > start:
        spans.append((departing, landing))
    elif returning is not None and returning > start:
        spans.append((returning, returning + timedelta(minutes=1)))
    return_stop = _latest_stop(data, "return")
    if departing is not None and return_stop is not None and return_stop > departing:
        spans.append((departing, return_stop))
    after_return = _latest_stop(data, "after_return")
    return_end = landing or returning or arrival
    if after_return is not None and after_return > return_end:
        spans.append((return_end, after_return))
    return _merge(spans)


def _return_end(data: dict[str, Any]) -> datetime | None:
    """The return lands when an approximate arrival is set, otherwise at departure."""
    departing = _stamp(data.get("return_date"), data.get("return_time"))
    landing = _stamp(data.get("return_arrival_date"), data.get("return_arrival_time"))
    if landing is not None and (departing is None or landing > departing):
        return landing
    return departing


def spans_overlap(
    left: list[tuple[datetime, datetime]], right: list[tuple[datetime, datetime]]
) -> bool:
    return any(overlaps(one, other) for one in left for other in right)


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


def occupied_message(
    aircraft: str,
    other_code: str,
    payload: dict[str, Any] | None,
    window: tuple[datetime, datetime] | None = None,
) -> str:
    if window:
        start, end = window
        start_label = start.strftime("%Y-%m-%d %H:%M")
        end_label = end.strftime("%H:%M" if start.date() == end.date() else "%Y-%m-%d %H:%M")
        moment = f" de {start_label} a {end_label}"
    else:
        when = schedule_label(payload)
        moment = f" el {when}" if when else ""
    return (
        f"{aircraft} está ocupado{moment} ({other_code}). "
        "Puedes programar otro vuelo fuera de ese intervalo."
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
