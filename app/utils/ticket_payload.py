"""Server-side validation of a ticket payload against its type's fields.

The equivalent of the Zod schema the reference builds from the same definition: the
client form is a convenience, this is the check. Pure functions: the service passes in
the field definitions, the caller's permissions and the active codes of the catalogs the
selects point to.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.config.tickets import (
    CHECKBOX_GROUP_MAX,
    PAYLOAD_MAX_KEYS,
    TEXT_MAX,
    TEXTAREA_MAX,
    FieldType,
)
from app.utils.money import to_decimal
from app.config.tickets import AMOUNT_MAX, INTEGER_MAX

STEP_GRANT_PREFIX = "step-field:"

REQUIRED_MESSAGE = "Este campo es obligatorio"
READ_ONLY_MESSAGE = "Este campo lo asigna el sistema"
UNKNOWN_MESSAGE = "Este campo no existe en el formulario"
FILE_MESSAGE = "Los archivos se adjuntan al registro, no se escriben en el formulario"

_TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?$")
_MIN_YEAR, _MAX_YEAR = 1900, 2200
_CLEARED = object()


@dataclass
class PayloadResult:
    payload: dict[str, Any] = field(default_factory=dict)
    #: Invalid values, by field key.
    errors: dict[str, str] = field(default_factory=dict)
    #: Keys the caller may not write (edit_permission), by field key.
    forbidden: dict[str, str] = field(default_factory=dict)
    #: Keys whose value changed (written and different from what was stored).
    changed: set[str] = field(default_factory=set)


def may_not_edit(definition: Any, held: frozenset[str]) -> bool:
    """True when this field is locked for the caller.

    A step grant (`step-field:<key>`) opens that field only. Sharing an edit
    permission with a step does not open a field that sits outside every step.
    """
    permission = getattr(definition, "edit_permission", None)
    if not permission or permission in held:
        return False
    return f"{STEP_GRANT_PREFIX}{definition.key}" not in held


def option_values(options: Iterable[Mapping[str, str]] | None) -> set[str]:
    return {str(o["value"]) for o in options or []}


def catalogs_needed(fields: Iterable[Any], keys: Iterable[str]) -> set[str]:
    """Catalog keys that must be loaded to validate the given payload keys."""
    wanted = set(keys)
    needed = {f.catalog for f in fields if f.key in wanted and f.type == "select" and f.catalog}
    if any(f.key == "fbo_services" and f.key in wanted for f in fields):
        needed.add("fbo_services")
    return needed


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _when_hidden(
    definition: Any, incoming: Mapping[str, Any], existing: Mapping[str, Any] | None
) -> bool:
    """A `when:<checkbox>` field is hidden while that box is off, so it is not required."""
    raw = str(getattr(definition, "depends_on", None) or "")
    if not raw.startswith("when:"):
        return False
    parent = raw[len("when:") :]
    value = incoming[parent] if parent in incoming else (existing or {}).get(parent)
    if isinstance(value, str):
        return value.strip() == ""
    return not bool(value)


def _normalize(
    definition: Any, value: Any, catalogs: Mapping[str, set[str]]
) -> tuple[Any, str | None]:
    kind = definition.type
    if kind in (FieldType.TEXT, FieldType.TEXTAREA):
        if not isinstance(value, str):
            return None, "Debe ser texto"
        text = value.strip()
        limit = TEXT_MAX if kind == FieldType.TEXT else TEXTAREA_MAX
        if len(text) > limit:
            return None, f"Máximo {limit} caracteres"
        return text, None
    if kind in (FieldType.NUMBER, FieldType.MONEY):
        number = to_decimal(value)
        if number is None:
            return None, "Debe ser un número"
        if abs(number) > AMOUNT_MAX:
            return None, "El valor es demasiado alto"
        if number < 0:
            return None, (
                "El monto no puede ser negativo"
                if kind == FieldType.MONEY
                else "El valor no puede ser negativo"
            )
        if isinstance(value, float) or "." in str(value):
            return float(number), None
        return int(number), None
    if kind == FieldType.INTEGER:
        number = to_decimal(value)
        if number is None:
            return None, "Debe ser un número"
        if number < 0:
            return None, "No puede ser negativo"
        if number != number.to_integral_value():
            return None, "Debe ser un número entero"
        if number > INTEGER_MAX:
            return None, "El valor es demasiado alto"
        return int(number), None
    if kind == FieldType.SELECT:
        if not isinstance(value, str) or not value.strip():
            return None, "Debe ser una de las opciones"
        chosen = value.strip()
        allowed = (
            catalogs.get(definition.catalog, set())
            if definition.catalog
            else option_values(definition.options)
        )
        if chosen not in allowed:
            return None, "Opción no válida"
        return chosen, None
    if kind == FieldType.DATE:
        if not isinstance(value, str):
            return None, "Fecha no válida (AAAA-MM-DD)"
        try:
            parsed = date.fromisoformat(value.strip())
        except ValueError:
            return None, "Fecha no válida (AAAA-MM-DD)"
        if not _MIN_YEAR <= parsed.year <= _MAX_YEAR or len(value.strip()) != 10:
            return None, "Fecha no válida (AAAA-MM-DD)"
        return parsed.isoformat(), None
    if kind == FieldType.TIME:
        if not isinstance(value, str) or not _TIME_PATTERN.match(value.strip()):
            return None, "Hora no válida (HH:MM)"
        return value.strip(), None
    if kind == FieldType.CHECKBOX:
        if not isinstance(value, bool):
            return None, "Debe ser verdadero o falso"
        return value, None
    if kind == FieldType.CHECKBOX_GROUP:
        if not isinstance(value, list) or len(value) > CHECKBOX_GROUP_MAX:
            return None, "Debe ser una lista de opciones"
        allowed = option_values(definition.options)
        if definition.key == "fbo_services":
            allowed |= catalogs.get("fbo_services", set())
        picked: list[str] = []
        for item in value:
            if not isinstance(item, str) or item not in allowed:
                return None, "Opción no válida"
            if item not in picked:
                picked.append(item)
        return picked, None
    if kind == FieldType.FILE:
        return None, FILE_MESSAGE
    return None, "Tipo de campo no soportado"


def _foreign_fbo_service(
    base: Mapping[str, Any],
    definitions: Mapping[str, Any],
    owners: Mapping[str, str | None],
) -> str | None:
    """A service stored on an FBO may be marked only for that FBO."""
    picked = base.get("fbo_services")
    definition = definitions.get("fbo_services")
    if definition is None or not isinstance(picked, list) or not picked:
        return None
    static = option_values(definition.options)
    fbo = str(base.get("fbo_name") or "").strip()
    for code in picked:
        if not isinstance(code, str) or code in static:
            continue
        if owners.get(code) != fbo:
            return "Ese servicio no es de este FBO"
    return None


def validate_payload(
    fields: Iterable[Any],
    incoming: Mapping[str, Any],
    *,
    existing: Mapping[str, Any] | None,
    creating: bool,
    held: frozenset[str],
    catalogs: Mapping[str, set[str]],
    service_owners: Mapping[str, str | None] | None = None,
) -> PayloadResult:
    """Validate the keys the caller sent and merge them over `existing`.

    On creation every required field must be present. On update only the keys sent are
    checked (an old ticket missing a field added to the type later must stay editable),
    but a required field cannot be cleared. Writing a read-only field, or one whose
    `edit_permission` the caller lacks, is refused unless the value does not change.
    """
    definitions = {f.key: f for f in fields}
    base = dict(existing or {})
    result = PayloadResult(payload=base)

    if len(incoming) > PAYLOAD_MAX_KEYS:
        result.errors["payload"] = "El formulario trae demasiados campos"
        return result

    for key, value in incoming.items():
        definition = definitions.get(key)
        if definition is None:
            # The list replaced this selector. A type that never got the field must still open.
            if key == "passenger_mode":
                continue
            result.errors[key] = UNKNOWN_MESSAGE
            continue
        cleared = _is_blank(value) and definition.type != FieldType.CHECKBOX
        hidden = _when_hidden(definition, incoming, existing)
        if cleared and hidden:
            if key not in base:
                continue
            if may_not_edit(definition, held):
                result.forbidden[key] = definition.label
            else:
                base.pop(key)
                result.changed.add(key)
            continue
        if cleared:
            if definition.read_only and not creating and key in base:
                result.errors[key] = READ_ONLY_MESSAGE
            elif definition.required and not definition.read_only:
                result.errors[key] = REQUIRED_MESSAGE
            elif key in base:
                if may_not_edit(definition, held):
                    result.forbidden[key] = definition.label
                else:
                    base.pop(key)
                    result.changed.add(key)
            continue
        if key in base and base[key] == value:
            # Unchanged: a value written before its field became a list (free text that is not
            # an option) must not block editing the rest of the record.
            continue
        normalized, error = _normalize(definition, value, catalogs)
        if error:
            result.errors[key] = error
            continue
        if base.get(key) == normalized and key in base:
            continue
        if definition.read_only:
            result.errors[key] = READ_ONLY_MESSAGE
            continue
        if may_not_edit(definition, held):
            result.forbidden[key] = definition.label
            continue
        base[key] = normalized
        result.changed.add(key)

    if creating:
        for definition in definitions.values():
            if _when_hidden(definition, incoming, existing):
                continue
            if definition.required and not definition.read_only and definition.key not in base:
                result.errors.setdefault(definition.key, REQUIRED_MESSAGE)
    if service_owners is not None and ({"fbo_services", "fbo_name"} & set(incoming)):
        mismatch = _foreign_fbo_service(base, definitions, service_owners)
        if mismatch and "fbo_services" not in result.errors:
            result.errors["fbo_services"] = mismatch
    return result


def hide_restricted(
    payload: Mapping[str, Any], fields: Iterable[Any], held: frozenset[str]
) -> dict[str, Any]:
    """The payload as a given caller may read it: fields behind `view_permission` are dropped."""
    hidden = {f.key for f in fields if f.view_permission and f.view_permission not in held}
    return {k: v for k, v in payload.items() if k not in hidden}


#: The flight itself. Crew and ground read it even when the rest of the ticket is not theirs.
BRIEFING_KEYS = frozenset(
    {
        "aircraft",
        "aircraft_brand",
        "aircraft_model",
        "regime",
        "kind",
        "service_type",
        "service_condition",
        "passenger_mode",
        "passengers",
        "passengers_adults",
        "passengers_minors",
        "passengers_seniors",
        "passengers_disability",
        "passengers_wheelchair",
        "origin",
        "date",
        "departure_time",
        "destination",
        "destination_date",
        "destination_time",
        "return_date",
        "return_time",
        "return_arrival_date",
        "return_arrival_time",
        "return_origin",
        "return_destination",
        "return_airport",
        "leg_alternates",
        "overnight_date",
        "overnight_from",
        "overnight_from_time",
        "overnight_until",
        "overnight_until_time",
        "exclusive_hold",
        "off_base",
        "off_base_fuel_liters",
        "off_base_fuel_slip",
        "off_base_catering",
        "stops",
        "boarding",
        "scope",
        "catering",
        "catering_detail",
        "captain",
        "copilot",
        "alternate",
        "observations",
        "fbo_processed",
        "fbo_name",
        "fbo_services",
        "fuel_requested",
        "fuel_quantity",
        "preflight_maintenance_note",
        "preflight_airworthy",
    }
)

GROUND_BRIEFING_KEYS = frozenset(
    {
        "aircraft",
        "aircraft_brand",
        "aircraft_model",
        "planned_fuel",
        "catering",
        "catering_detail",
        "fbo_processed",
        "fbo_name",
        "fbo_services",
        "off_base",
        "passengers",
        "passengers_adults",
        "passengers_minors",
        "passengers_seniors",
        "passenger_mode",
        "service_type",
    }
)
MAINTENANCE_BRIEFING_KEYS = frozenset(
    {
        "aircraft",
        "aircraft_brand",
        "aircraft_model",
        "crew_inspection",
        "preflight_findings",
        "preflight_detail",
        "preflight_ata_chapter",
        "aircraft_reported",
        "failure_description",
    }
)
AVSEC_BRIEFING_KEYS = frozenset(
    {
        "aircraft",
        "aircraft_brand",
        "aircraft_model",
        "date",
        "departure_time",
        "fbo_processed",
        "fbo_name",
        "fbo_services",
        "passengers",
        "passengers_adults",
        "passengers_minors",
        "passengers_seniors",
        "passenger_mode",
    }
)
REPORT_FINDING_KEYS = frozenset(
    {
        "has_finding",
        "system",
        "ata_chapter",
        "ata_failure_code",
        "description",
        "observations",
        "photo",
    }
)


def visible_payload(
    payload: Mapping[str, Any],
    fields: Iterable[Any],
    held: frozenset[str],
    *,
    sees_full: bool = True,
    own_steps: set[str] | None = None,
    role_code: str | None = None,
    type_code: str | None = None,
) -> dict[str, Any]:
    """What this role may read.

    A role that does not see the whole ticket keeps its own steps, the fields it may edit,
    the system fields that nobody types, and the flight briefing. Another role's answers stay out.
    """
    fields = tuple(fields)
    hidden = {f.key for f in fields if f.view_permission and f.view_permission not in held}
    scoped = False
    if not sees_full:
        own = own_steps or set()
        briefing = BRIEFING_KEYS
        operation_briefings = {
            "ground": GROUND_BRIEFING_KEYS,
            "maintenance": MAINTENANCE_BRIEFING_KEYS,
            "avsec": AVSEC_BRIEFING_KEYS,
        }
        if type_code == "operation" and role_code in operation_briefings:
            briefing = operation_briefings[role_code]
            scoped = True
        elif type_code == "technical_report" and role_code in {"maintenance", "avsec", "ground"}:
            briefing = REPORT_FINDING_KEYS if role_code != "ground" else frozenset({"has_finding"})
            scoped = True
        for field in fields:
            if field.key in briefing:
                continue
            step = (getattr(field, "step_code", None) or "").strip()
            if step and step in own:
                continue
            if (
                not scoped
                and getattr(field, "edit_permission", None)
                and field.edit_permission in held
            ):
                continue
            if not scoped and not step and not getattr(field, "edit_permission", None):
                continue
            hidden.add(field.key)
    defined = {field.key for field in fields}
    return {k: v for k, v in payload.items() if k not in hidden and (not scoped or k in defined)}


def missing_labels(errors: Mapping[str, str], labels: Mapping[str, str]) -> list[str]:
    return [labels.get(k, k) for k, m in errors.items() if m == REQUIRED_MESSAGE]
