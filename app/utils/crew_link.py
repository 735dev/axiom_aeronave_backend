"""The fixed crew of a tail is two people: a pilot and a copilot.

The sheet stores their names. A name that matches an active user of that role
also sets that user's aircraft. A name that matches nobody is left on the sheet
and does not move anyone. Clearing the name releases whoever of that role was
on the tail.
"""

from __future__ import annotations

import json
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.access import AppUser, Role

ROLE_PILOT = "pilot"
ROLE_COPILOT = "copilot"
FLIGHT_CREW = frozenset({ROLE_PILOT, ROLE_COPILOT})
_UNCHANGED = object()


def shares_operational_step(
    role_code: str | None, step_role_code: str | None, *, signature: bool
) -> bool:
    """Captain and copilot record the same operational steps. A signature stays personal."""
    if signature or not role_code or not step_role_code or role_code == step_role_code:
        return False
    return role_code in FLIGHT_CREW and step_role_code in FLIGHT_CREW


def sheet_people(extra: str | None) -> tuple[str, str]:
    if not extra or not str(extra).strip():
        return "", ""
    try:
        raw = json.loads(extra)
    except json.JSONDecodeError:
        return "", ""
    if not isinstance(raw, dict):
        return "", ""
    return _text(raw.get("captain")), _text(raw.get("copilot"))


def desired_aircraft(
    role: str,
    name: str,
    current: str | None,
    *,
    tail: str,
    captain: str,
    copilot: str,
    captain_found: bool,
    copilot_found: bool,
) -> str | None | object:
    """The aircraft this person should keep, or `_UNCHANGED`."""
    if role == ROLE_PILOT:
        wanted, found = captain, captain_found
    elif role == ROLE_COPILOT:
        wanted, found = copilot, copilot_found
    else:
        return _UNCHANGED
    if wanted and name.strip() == wanted:
        return tail
    if current == tail and (not wanted or found):
        return None
    return _UNCHANGED


def fill_sheet_people(
    payload: dict,
    *,
    aircraft_key: str | None,
    captain_key: str | None,
    copilot_key: str | None,
    sheets: dict[str, str | None],
    captains: Iterable[str],
    copilots: Iterable[str],
) -> None:
    """Copy the sheet crew onto an empty operation field when that person is a user."""
    if not aircraft_key:
        return
    aircraft = payload.get(aircraft_key)
    if not isinstance(aircraft, str) or aircraft not in sheets:
        return
    captain, copilot = sheet_people(sheets.get(aircraft))
    _fill(payload, captain_key, captain, set(captains))
    _fill(payload, copilot_key, copilot, set(copilots))


async def bind_fixed_crew(session: AsyncSession, tail: str, extra: str | None) -> None:
    captain, copilot = sheet_people(extra)
    rows = (
        await session.execute(
            select(AppUser, Role.code)
            .join(Role, Role.id == AppUser.role_id)
            .where(Role.code.in_((ROLE_PILOT, ROLE_COPILOT)), AppUser.is_active.is_(True))
        )
    ).all()
    names = {(code, user.full_name.strip()): user for user, code in rows}
    captain_found = bool(captain) and (ROLE_PILOT, captain) in names
    copilot_found = bool(copilot) and (ROLE_COPILOT, copilot) in names
    for user, code in rows:
        nxt = desired_aircraft(
            code,
            user.full_name,
            user.aircraft_id,
            tail=tail,
            captain=captain,
            copilot=copilot,
            captain_found=captain_found,
            copilot_found=copilot_found,
        )
        if nxt is _UNCHANGED or nxt == user.aircraft_id:
            continue
        user.aircraft_id = nxt if isinstance(nxt, str) else None


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _fill(payload: dict, key: str | None, name: str, allowed: set[str]) -> None:
    if not key or not name or name not in allowed:
        return
    current = payload.get(key)
    if isinstance(current, str) and current.strip():
        return
    payload[key] = name
