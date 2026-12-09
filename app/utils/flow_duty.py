"""Who still has to load each step of a flight.

The step names its area. The captain or copilot written on the flight is that
person when the step belongs to their area. Otherwise it is the first active
user of the area. An area with nobody stays on the list so it can be filled.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.config.tickets import DecisionValue

_DONE = DecisionValue.DONE.value
_SKIP = DecisionValue.NOT_APPLICABLE.value
_NAMED = {"pilot": "captain", "copilot": "copilot"}


@dataclass(frozen=True)
class FlowStep:
    code: str
    name: str
    role_code: str
    role_name: str
    requires_signature: bool


@dataclass(frozen=True)
class FlowUser:
    id: str
    full_name: str


@dataclass(frozen=True)
class FlowField:
    key: str
    step_code: str
    label: str
    type: str
    depends_on: str | None


@dataclass(frozen=True)
class FlowDecision:
    step_code: str
    decision: str
    signed: bool


@dataclass(frozen=True)
class PendingDuty:
    step_code: str
    step_name: str
    role_code: str
    role_name: str
    user_id: str | None
    full_name: str | None
    pending: tuple[str, ...]


@dataclass(frozen=True)
class AreaGap:
    role_code: str
    role_name: str


def flow_duties(
    steps: list[FlowStep],
    decisions: list[FlowDecision],
    users_by_role: dict[str, list[FlowUser]],
    fields: list[FlowField],
    payload: dict | None,
    *,
    captain: str | None,
    copilot: str | None,
) -> tuple[list[PendingDuty], list[AreaGap]]:
    """Open steps, each with one person, and every area of the flow that has nobody."""
    data = payload if isinstance(payload, dict) else {}
    named = {"captain": captain or "", "copilot": copilot or ""}
    decided = {item.step_code: item for item in decisions}
    duties: list[PendingDuty] = []
    gaps: list[AreaGap] = []
    seen_gaps: set[str] = set()
    for step in steps:
        person = _person(step.role_code, users_by_role, named)
        if step.role_code not in seen_gaps and person is None:
            seen_gaps.add(step.role_code)
            gaps.append(AreaGap(step.role_code, step.role_name))
        if _closed(step, decided.get(step.code)):
            continue
        duties.append(
            PendingDuty(
                step_code=step.code,
                step_name=step.name,
                role_code=step.role_code,
                role_name=step.role_name,
                user_id=person.id if person else None,
                full_name=person.full_name if person else None,
                pending=_uploads(step, fields, data),
            )
        )
    return duties, gaps


def _person(
    role_code: str,
    users_by_role: dict[str, list[FlowUser]],
    named: dict[str, str],
) -> FlowUser | None:
    pool = users_by_role.get(role_code) or []
    if not pool:
        return None
    source = _NAMED.get(role_code)
    wanted = named.get(source, "").strip().casefold() if source else ""
    if wanted:
        for user in pool:
            if user.full_name.strip().casefold() == wanted:
                return user
    return pool[0]


def _closed(step: FlowStep, decision: FlowDecision | None) -> bool:
    if decision is None:
        return False
    if decision.decision == _SKIP:
        return True
    if decision.decision != _DONE:
        return False
    if step.requires_signature and not decision.signed:
        return False
    return True


def _uploads(step: FlowStep, fields: list[FlowField], payload: dict) -> tuple[str, ...]:
    labels: list[str] = []
    for field in fields:
        if field.step_code != step.code or field.type != "file":
            continue
        if not _shown(field.depends_on, payload):
            continue
        if _filled(payload.get(field.key)):
            continue
        labels.append(field.label)
    return tuple(labels) if labels else (step.name,)


def _shown(depends_on: str | None, payload: dict) -> bool:
    if not depends_on or not depends_on.startswith("when:"):
        return True
    value = payload.get(depends_on.split(":", 1)[1])
    return value is True or value == "true" or value == 1 or value == "1"


def _filled(value: object) -> bool:
    if value is None or value is False:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict)):
        return len(value) > 0
    return bool(value)
