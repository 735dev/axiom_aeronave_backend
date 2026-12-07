"""The aircraft row stores the model code in `extra`. A blank update must not drop it.

Creating a model from the tail form used to rename the aircraft and then save
the form's previous extra, which is empty once the person starts typing a model
that is not in the list. The new code has to win. If it never arrives, the
model already stored stays.
"""

from __future__ import annotations


def resolve_aircraft_extra(previous: str | None, incoming: str | None, *, sent: bool) -> str | None:
    if not sent:
        return (previous or "").strip() or None
    text = (incoming or "").strip()
    if text:
        return text
    return (previous or "").strip() or None
