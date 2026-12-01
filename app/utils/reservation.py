"""Same tail, same day, same departure hour is one reservation."""

from __future__ import annotations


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
    return (
        f"{aircraft} ya está reservada el {day} a las {hour} ({other_code}). "
        "El mismo día puede tener otro vuelo, a otra hora."
    )
