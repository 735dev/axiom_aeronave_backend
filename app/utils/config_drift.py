"""What the seed describes and an existing database does not have yet.

The start-up seed leaves an existing ticket type alone, so a new field, step, status or option
needs its `apply_*` script. This comparison tells when one is missing.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from app.utils.seed_loader import SeedData


@dataclass(frozen=True)
class TypeState:
    # Field key -> values of its fixed options.
    fields: Mapping[str, set[str]]
    steps: set[str]
    statuses: set[str]


@dataclass
class Drift:
    # The forms do not match the code: something will fail or stay hidden.
    missing: list[str] = field(default_factory=list)
    # An administrator may have decided these on purpose.
    grants: list[str] = field(default_factory=list)


def _codes(rows: Iterable[Mapping[str, Any]] | None, key: str = "code") -> set[str]:
    return {str(row[key]) for row in rows or []}


def config_drift(
    seeds: SeedData, types: Mapping[str, TypeState], roles: Mapping[str, set[str]]
) -> Drift:
    drift = Drift()
    for spec in seeds.ticket_types:
        code, state = spec["code"], types.get(spec["code"])
        if state is None:
            drift.missing.append(f"tipo {code}")
            continue
        for item in spec["fields"]:
            if item["key"] not in state.fields:
                drift.missing.append(f"campo {code}.{item['key']}")
                continue
            absent = _codes(item.get("options"), "value") - state.fields[item["key"]]
            drift.missing += [f"opción {code}.{item['key']}={value}" for value in sorted(absent)]
        for label, wanted, held in (
            ("paso", _codes(spec.get("steps")), state.steps),
            ("estado", _codes(spec.get("statuses")), state.statuses),
        ):
            drift.missing += [f"{label} {code}.{name}" for name in sorted(wanted - held)]
    for role in seeds.roles:
        code = role["code"]
        if not isinstance(role["permissions"], list):
            continue
        if code not in roles:
            drift.missing.append(f"rol {code}")
            continue
        wanted = {*role["permissions"], *seeds.role_type_grants.get(code, [])}
        drift.grants += [f"{code} no tiene {name}" for name in sorted(wanted - roles[code])]
        drift.grants += [f"{code} tiene de más {name}" for name in sorted(roles[code] - wanted)]
    return drift
