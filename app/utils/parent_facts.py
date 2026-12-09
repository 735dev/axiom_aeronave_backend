"""Facts the parent flight already holds, copied onto a child that left them blank."""

from __future__ import annotations

from typing import Any

# The child form hides these when the parent type already asks them.
INHERITED_KEYS = frozenset({"scope", "actual_departure"})


def inherit_parent_facts(
    child_keys: set[str],
    child_payload: dict[str, Any] | None,
    parent_keys: set[str],
    parent_payload: dict[str, Any] | None,
) -> dict[str, Any]:
    """Copy a parent fact into the child only when the child left that key blank."""
    body = dict(child_payload or {})
    source = parent_payload or {}
    for key in INHERITED_KEYS:
        if key not in child_keys or key not in parent_keys:
            continue
        current = body.get(key)
        if isinstance(current, str) and current.strip():
            continue
        if current not in (None, ""):
            continue
        parent_value = source.get(key)
        if isinstance(parent_value, str):
            parent_value = parent_value.strip()
        if parent_value in (None, ""):
            continue
        body[key] = parent_value
    return body
