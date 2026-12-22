"""Aircraft time (ACTT) from the minutes the flight operated.

Six minutes are one tenth of an hour. 120 minutes divided by 6 is 20 tenths,
and 20 times 0.1 is 2.0. Maintenance follows that figure. Billing also keeps
the raw minutes.

Actual clocks take precedence when the crew records them. Planned route clocks
provide the estimate until then.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.utils.route_order import parse_stops, route_order_problem

MINUTES_KEY = "operated_minutes"
ACTT_KEY = "actt"


def _clock(value: Any) -> int | None:
    if not isinstance(value, str) or len(value) not in (5, 8) or value[2] != ":":
        return None
    if len(value) == 8 and (value[5] != ":" or not value[6:].isdigit() or int(value[6:]) > 59):
        return None
    hours, minutes = value[:2], value[3:5]
    if not (hours.isdigit() and minutes.isdigit()):
        return None
    hour, minute = int(hours), int(minutes)
    if hour > 23 or minute > 59:
        return None
    return hour * 60 + minute


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _departure(data: dict[str, Any]) -> int | None:
    actual = _clock(data.get("actual_departure"))
    return actual if actual is not None else _clock(data.get("departure_time"))


def arrival_confirmed(payload: dict[str, Any] | None) -> bool:
    return _clock((payload or {}).get("actual_arrival")) is not None


def _block_minutes(
    start: int | None,
    end: int | None,
    departure_day: str,
    arrival_day: str,
    next_day: bool = False,
) -> int | None:
    if start is None or end is None:
        return None
    days = 0
    if departure_day and arrival_day:
        try:
            days = (date.fromisoformat(arrival_day) - date.fromisoformat(departure_day)).days
        except ValueError:
            return None
    if days < 0:
        return None
    minutes = days * 24 * 60 + end - start
    if days == 0 and minutes < 0 and next_day:
        minutes += 24 * 60
    return minutes if minutes > 0 else None


def _fly_through(
    start: tuple[str, int | None],
    stops: list[dict[str, str]],
    end: tuple[str, int | None] | None,
    final_actual: int | None = None,
    next_day: bool = False,
) -> int | None:
    """Sum takeoff to landing for every leg. Ground time is excluded."""
    previous_day, previous_clock = start
    total = 0
    for index, stop in enumerate(stops):
        final_stop = end is None and index == len(stops) - 1
        arrival_day = stop["date"] or previous_day
        arrival_clock = (
            final_actual if final_stop and final_actual is not None else _clock(stop["time"])
        )
        minutes = _block_minutes(
            previous_clock, arrival_clock, previous_day, arrival_day, final_stop and next_day
        )
        if minutes is None:
            return None
        total += minutes
        if final_stop:
            return total
        previous_day = stop["departureDate"] or arrival_day
        previous_clock = _clock(stop["departureTime"])
    if end is None:
        return total
    day, clock = end
    minutes = _block_minutes(previous_clock, clock, previous_day, day or previous_day, next_day)
    return total + minutes if minutes is not None else None


def operated_minutes(payload: dict[str, Any] | None) -> int | None:
    """Sum all complete flight blocks without time spent on the ground."""
    data = payload or {}
    actual_arrival = _clock(data.get("actual_arrival"))
    outbound_day = _text(data.get("date"))
    destination_day = _text(data.get("destination_date")) or outbound_day
    return_day = _text(data.get("return_date")) or outbound_day
    return_arrival_day = _text(data.get("return_arrival_date")) or return_day
    condition = data.get("service_condition")
    round_trip = (
        "round_trip" in condition if isinstance(condition, list) else condition == "round_trip"
    ) or bool(
        _text(data.get("return_date"))
        or _text(data.get("return_time"))
        or _text(data.get("return_arrival_date"))
        or _text(data.get("return_arrival_time"))
    )
    next_day = bool(data.get("arrival_next_day"))
    stops = parse_stops(data.get("stops"))
    outbound = [row for row in stops if row["position"] == "outbound"]
    reposition = [row for row in stops if row["position"] == "after_destination"]
    inbound = [row for row in stops if row["position"] == "return"]
    continuation = [row for row in stops if row["position"] == "after_return"]
    destination_is_final = not round_trip and not reposition
    return_is_final = round_trip and not continuation
    destination_clock = (
        actual_arrival
        if destination_is_final and actual_arrival is not None
        else _clock(data.get("destination_time"))
    )
    blocks = [
        _fly_through(
            (_text(data.get("date")), _departure(data)),
            outbound,
            (destination_day, destination_clock),
            next_day=destination_is_final and next_day,
        )
    ]
    if reposition:
        first = reposition[0]
        blocks.append(
            _fly_through(
                (first["startDate"] or destination_day, _clock(first["startTime"])),
                reposition,
                None,
                actual_arrival if not round_trip else None,
                not round_trip and next_day,
            )
        )
    if round_trip:
        return_clock = (
            actual_arrival
            if return_is_final and actual_arrival is not None
            else _clock(data.get("return_arrival_time"))
        )
        blocks.append(
            _fly_through(
                (return_day, _clock(data.get("return_time"))),
                inbound,
                (return_arrival_day, return_clock),
                next_day=return_is_final and next_day,
            )
        )
    if continuation:
        first = continuation[0]
        blocks.append(
            _fly_through(
                (first["startDate"] or return_arrival_day, _clock(first["startTime"])),
                continuation,
                None,
                actual_arrival,
                next_day,
            )
        )
    if any(minutes is None for minutes in blocks):
        return None
    return sum(minutes for minutes in blocks if minutes is not None)


def route_confirmation(payload: dict[str, Any]) -> dict[str, Any] | None:
    """The legacy confirmation clocks derived from a complete, dated flown route."""

    def complete(day: Any, clock: Any) -> bool:
        if not isinstance(day, str) or _clock(clock) is None:
            return False
        try:
            return date.fromisoformat(day).isoformat() == day
        except ValueError:
            return False

    condition = payload.get("service_condition")
    round_trip = (
        "round_trip" in condition if isinstance(condition, list) else condition == "round_trip"
    ) or bool(
        payload.get("return_date")
        or payload.get("return_time")
        or payload.get("return_arrival_date")
        or payload.get("return_arrival_time")
    )
    if not complete(payload.get("date"), payload.get("departure_time")) or not complete(
        payload.get("destination_date"), payload.get("destination_time")
    ):
        return None
    if round_trip and (
        not complete(payload.get("return_date"), payload.get("return_time"))
        or not complete(payload.get("return_arrival_date"), payload.get("return_arrival_time"))
    ):
        return None
    stops = parse_stops(payload.get("stops"))
    for position in ("outbound", "after_destination", "return", "after_return"):
        group = [stop for stop in stops if stop["position"] == position]
        if not group:
            continue
        if position in ("after_destination", "after_return") and not complete(
            group[0]["startDate"], group[0]["startTime"]
        ):
            return None
        for index, stop in enumerate(group):
            if not complete(stop["date"], stop["time"]):
                return None
            if (position in ("outbound", "return") or index < len(group) - 1) and not complete(
                stop["departureDate"], stop["departureTime"]
            ):
                return None
    final_group = [
        stop
        for stop in stops
        if stop["position"] == ("after_return" if round_trip else "after_destination")
    ]
    arrival_day = (
        final_group[-1]["date"]
        if final_group
        else payload.get("return_arrival_date" if round_trip else "destination_date")
    )
    arrival_clock = (
        final_group[-1]["time"]
        if final_group
        else payload.get("return_arrival_time" if round_trip else "destination_time")
    )
    if route_order_problem(payload):
        return None
    if (
        not complete(arrival_day, arrival_clock)
        or operated_minutes(
            {**payload, "actual_departure": None, "actual_arrival": None, "arrival_next_day": False}
        )
        is None
    ):
        return None
    return {
        "actual_departure": payload["departure_time"],
        "actual_arrival": arrival_clock,
        "arrival_next_day": arrival_day > payload["date"],
    }


def actt_from_minutes(minutes: int) -> str:
    """One decimal hour. The tenth is `minutes / 6 * 0.1`, half up."""
    tenths = (Decimal(minutes) / Decimal(6)) * Decimal("0.1")
    return format(tenths.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP), "f")


def stamp_actt(payload: dict[str, Any]) -> None:
    """Write or clear the two figures. Callers persist `payload` afterwards."""
    minutes = operated_minutes(payload)
    if minutes is None:
        payload.pop(MINUTES_KEY, None)
        payload.pop(ACTT_KEY, None)
        return
    payload[MINUTES_KEY] = minutes
    payload[ACTT_KEY] = actt_from_minutes(minutes)
