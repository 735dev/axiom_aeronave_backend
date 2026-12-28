"""tickets.correct opens every component. It does not replace decide-any on steps."""

from types import SimpleNamespace

from app.services.ticket_service import fields_open_to, held_for_step_write
from app.utils.ticket_access import can_correct, can_status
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


def test_the_global_permission_and_the_type_one_both_count():
    assert can_correct(frozenset({"tickets.correct"}), "operation")
    assert can_correct(frozenset({"tickets.correct.operation"}), "operation")
    assert not can_correct(frozenset({"tickets.correct.expense"}), "operation")
    assert not can_correct(frozenset({"tickets.edit", "tickets.decide_any"}), "operation")


def test_moving_the_status_is_not_the_same_as_editing_or_correcting():
    assert can_status(frozenset({"tickets.status"}), "operation")
    assert can_status(frozenset({"tickets.status.technical_report"}), "technical_report")
    assert not can_status(frozenset({"tickets.status.expense"}), "operation")
    assert not can_status(frozenset({"tickets.edit"}), "operation")
    assert not can_status(frozenset({"tickets.correct"}), "operation")


def test_a_correction_may_write_a_field_locked_to_another_permission():
    fields = [
        field("captain", edit_permission="operations.instruction"),
        field(
            "corrective_action",
            step_code="diagnosis",
            edit_permission="tickets.edit.technical_report",
        ),
    ]
    held = fields_open_to(frozenset({"tickets.correct"}), fields, unrestricted=True)
    result = validate_payload(
        fields,
        {"captain": "Rodríguez", "corrective_action": "Filtro"},
        existing={},
        creating=False,
        held=held,
        catalogs={},
    )
    assert result.forbidden == {}
    assert set(result.changed) == {"captain", "corrective_action"}


def test_without_the_permission_the_same_field_stays_closed():
    fields = [field("captain", edit_permission="operations.instruction")]
    held = fields_open_to(frozenset({"operations.request"}), fields, unrestricted=False)
    result = validate_payload(
        fields,
        {"captain": "Rodríguez"},
        existing={},
        creating=False,
        held=held,
        catalogs={},
    )
    assert "captain" in result.forbidden
    assert held == held_for_step_write(frozenset({"operations.request"}), fields)
