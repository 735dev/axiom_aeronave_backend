"""Lee el seed real. Los datos están en tvo_17nov.json.

init no carga ese archivo. seeds.json sigue siendo el sistema de demostración.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PATH = Path(__file__).with_name("tvo_17nov.json")


def load_real_seed(path: Path = PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


_DATA = load_real_seed()
_CATALOGS = _DATA["catalogs"]
_RETIRE = _DATA["retire"]
_GROUND = _DATA["ground_form"]

RETIRED_TAILS = tuple(_RETIRE["aircrafts"])
RETIRED_MODELS = tuple(_RETIRE["aircraft_models"])
RETIRED_AIRPORTS = tuple(_RETIRE["airports"])
OPERATION_KINDS = tuple(_CATALOGS["operation_kinds"])
MODELS = tuple(_CATALOGS["aircraft_models"])
FLEET = tuple(_CATALOGS["aircrafts"])
BROKERS = tuple(_CATALOGS["fuel_suppliers"])
FBO = _CATALOGS["fbos"][0]
AIRPORTS = tuple(_CATALOGS["airports"])


def sheet_extra(aircraft: dict[str, Any]) -> str:
    """Ficha operativa tal como viene en el JSON."""
    return json.dumps(aircraft["sheet"], ensure_ascii=False, separators=(",", ":"))


def _insert(rows: list[dict[str, Any]], anchor: str, field: dict[str, Any]) -> None:
    current = next((row for row in rows if row["key"] == field["key"]), None)
    if current is not None:
        current.update(field)
        return
    index = next((i for i, row in enumerate(rows) if row["key"] == anchor), len(rows) - 1)
    rows.insert(index + 1, field)


def patch_operation_fields(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ajusta el formulario de tierra al formato del 17-11. No inventa tarifas."""
    rows = [dict(field) for field in fields]
    by_key = {row["key"]: row for row in rows}
    if "tow_lines" in by_key:
        by_key["tow_lines"]["help"] = _GROUND["tow_help"]
    if "fuel_slip" in by_key:
        by_key["fuel_slip"]["label"] = _GROUND["fuel_slip_label"]
    template = rows[0] if rows else {}
    for field in _GROUND["fields"]:
        _insert(rows, field["after"], _ground_field(template, **_field_values(field)))
    return rows


def _field_values(field: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in field.items() if key != "after"}


def _ground_field(template: dict[str, Any], **values: Any) -> dict[str, Any]:
    row = {key: template.get(key) for key in template}
    row.update(
        required=False,
        read_only=False,
        help=None,
        options=None,
        catalog=None,
        role=None,
        view_permission=None,
        edit_permission=None,
        step_code="ground",
    )
    row.update(values)
    return row
