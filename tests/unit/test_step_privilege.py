"""tickets.decide_any may fill another role's step fields. It does not open loose fields."""

from types import SimpleNamespace

from app.config.tickets import PERM_DECIDE_ANY
from app.services.ticket_service import held_for_step_write
from app.utils.ticket_payload import validate_payload


def field(key, **extra):
    base = dict(
        key=key,
        type="textarea",
        catalog=None,
        options=None,
        required=False,
        read_only=False,
        edit_permission=None,
        step_code=None,
        label=key,
    )
    return SimpleNamespace(**{**base, **extra})


def test_decide_any_may_write_a_step_field_locked_to_another_role():
    fields = [
        field(
            "corrective_action",
            step_code="diagnosis",
            edit_permission="tickets.edit.technical_report",
        ),
        field("route_note", edit_permission="operations.request"),
    ]
    held = held_for_step_write(frozenset({PERM_DECIDE_ANY}), fields)
    step = validate_payload(
        fields,
        {"corrective_action": "Cambio de filtro"},
        existing={},
        creating=False,
        held=held,
        catalogs={},
    )
    loose = validate_payload(
        fields,
        {"route_note": "cambiar ruta"},
        existing={},
        creating=False,
        held=held,
        catalogs={},
    )
    assert "corrective_action" in step.changed
    assert "route_note" in loose.forbidden


def test_decide_any_does_not_open_a_loose_field_sharing_the_step_permission():
    fields = [
        field("dosa_noted", step_code="planning", edit_permission="operations.instruction"),
        field("fbo_processed", edit_permission="operations.instruction"),
    ]
    held = held_for_step_write(frozenset({PERM_DECIDE_ANY}), fields)
    step = validate_payload(
        fields, {"dosa_noted": "anotado"}, existing={}, creating=False, held=held, catalogs={}
    )
    loose = validate_payload(
        fields, {"fbo_processed": "si"}, existing={}, creating=False, held=held, catalogs={}
    )
    assert "dosa_noted" in step.changed
    assert "fbo_processed" in loose.forbidden


def test_the_step_role_still_cannot_write_a_field_it_does_not_hold():
    fields = [
        field(
            "corrective_action",
            step_code="diagnosis",
            edit_permission="tickets.edit.technical_report",
        ),
    ]
    held = held_for_step_write(frozenset({"tickets.edit"}), fields)
    result = validate_payload(
        fields,
        {"corrective_action": "Cambio de filtro"},
        existing={},
        creating=False,
        held=held,
        catalogs={},
    )
    assert "corrective_action" in result.forbidden
