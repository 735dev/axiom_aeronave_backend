"""Aircraft time (ACTT) from the minutes the flight actually operated.

Six minutes are one tenth of an hour. 120 minutes divided by 6 is 20 tenths,
and 20 times 0.1 is 2.0. Maintenance follows that figure. Billing also keeps
the raw minutes.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

DEPARTURE = "actual_departure"
ARRIVAL = "actual_arrival"
NEXT_DAY = "arrival_next_day"
MINUTES_KEY = "operated_minutes"
ACTT_KEY = "actt"


def _clock(value: Any) -> int | None:
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        return None
    hours, minutes = value[:2], value[3:]
    if not (hours.isdigit() and minutes.isdigit()):
        return None
    hour, minute = int(hours), int(minutes)
    if hour > 23 or minute > 59:
        return None
    return hour * 60 + minute


def operated_minutes(payload: dict[str, Any] | None) -> int | None:
    """Minutes from the real departure to the real arrival. None until both clocks exist."""
    data = payload or {}
    start, end = _clock(data.get(DEPARTURE)), _clock(data.get(ARRIVAL))
    if start is None or end is None or start == end:
        return None
    if end < start:
        if not data.get(NEXT_DAY):
            return None
        end += 24 * 60
    return end - start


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
