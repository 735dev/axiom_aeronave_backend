"""One way to say who flies: typed counts, or the named list. Never both.

A list uses each birth date against the departure day. A minor is under 18.
A senior is 60 or older. Everyone else is an adult. On a stop, each person
names the airport where they get off; an empty choice means the final destination.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.utils.headcount import COUNT_KEYS
from app.utils.person_identity import travel_day

MODE_COUNTS = "counts"
MODE_PEOPLE = "people"
LEG_OUT = "out"
LEG_BACK = "back"
LEG_BOTH = "both"
LEGS = frozenset({LEG_OUT, LEG_BACK, LEG_BOTH})
MINOR_UNTIL = 18
SENIOR_FROM = 60


def flight_day(payload: dict[str, Any] | None) -> date:
    raw = (payload or {}).get("date")
    if isinstance(raw, str) and raw.strip():
        try:
            return date.fromisoformat(raw.strip()[:10])
        except ValueError:
            pass
    return travel_day(payload) or date.today()


def age_on(birth: date, day: date) -> int:
    years = day.year - birth.year
    if (day.month, day.day) < (birth.month, birth.day):
        years -= 1
    return years


def age_group(birth: date | None, day: date) -> str:
    """`minor`, `adult` or `senior`. A missing birth date counts as an adult."""
    if birth is None:
        return "adult"
    years = age_on(birth, day)
    if years < MINOR_UNTIL:
        return "minor"
    if years >= SENIOR_FROM:
        return "senior"
    return "adult"


def write_people_counts(payload: dict[str, Any], births: list[date | None], day: date) -> None:
    """The list is the only source. Typed counts and boarding lines are replaced."""
    tally = {"adult": 0, "minor": 0, "senior": 0}
    for birth in births:
        tally[age_group(birth, day)] += 1
    payload["passengers_adults"] = tally["adult"]
    payload["passengers_minors"] = tally["minor"]
    payload["passengers_seniors"] = tally["senior"]
    payload["passengers"] = len(births)
    payload["boarding"] = ""


def clear_people_counts(payload: dict[str, Any]) -> None:
    for key in (*COUNT_KEYS, "boarding"):
        payload[key] = "" if key == "boarding" else 0
    payload["passengers"] = 0


def condition_modes(payload: dict[str, Any] | None) -> list[str]:
    raw = (payload or {}).get("service_condition")
    if isinstance(raw, list):
        return [item.strip() for item in raw if isinstance(item, str) and item.strip()]
    if isinstance(raw, str) and raw.strip():
        return [raw.strip()]
    return []


def pickup_codes(payload: dict[str, Any] | None) -> list[str]:
    """Origin and each stop. The final destination is not a place to board that leg."""
    data = payload or {}
    codes: list[str] = []
    origin = str(data.get("origin") or "").strip().upper()
    if origin:
        codes.append(origin)
    stops = data.get("stops")
    if isinstance(stops, str):
        for line in stops.splitlines():
            part = line.strip().split()
            if part:
                code = part[0].strip().upper()
                if code and code not in codes:
                    codes.append(code)
    return codes


def boarding_problem(payload: dict[str, Any] | None, code: str | None) -> str | None:
    chosen = (code or "").strip().upper()
    if not chosen:
        return None
    if chosen not in pickup_codes(payload):
        return "El aeropuerto donde se recoge no está en la ruta."
    return None


def leg_value(raw: str | None, *, round_trip: bool) -> str | None:
    """`None` when this ticket is not a round trip. Otherwise out, back or both."""
    if not round_trip:
        return None
    chosen = (raw or "").strip().lower()
    if chosen in LEGS:
        return chosen
    return LEG_BOTH


def landing_codes(payload: dict[str, Any] | None) -> list[str]:
    """Stop airports, then the final destination. The origin is not a place to get off."""
    data = payload or {}
    codes: list[str] = []
    stops = data.get("stops")
    if isinstance(stops, str):
        for line in stops.splitlines():
            part = line.strip().split()
            if part:
                codes.append(part[0].strip().upper())
    destination = str(data.get("destination") or "").strip().upper()
    if destination:
        codes.append(destination)
    seen: list[str] = []
    for code in codes:
        if code and code not in seen:
            seen.append(code)
    return seen


def landing_problem(payload: dict[str, Any] | None, code: str | None) -> str | None:
    """Where this person gets off, or None when they continue to the final destination."""
    chosen = (code or "").strip().upper()
    if not chosen:
        return None
    allowed = landing_codes(payload)
    if chosen not in allowed:
        return "El aeropuerto donde se baja no está en la ruta."
    destination = str((payload or {}).get("destination") or "").strip().upper()
    if destination and chosen == destination:
        return None
    return None
