"""Operation tickets ignore the global create grant."""

from app.utils.ticket_access import can_create


def test_global_create_opens_an_expense_and_not_an_operation():
    held = frozenset({"tickets.create"})
    assert can_create(held, "expense") is True
    assert can_create(held, "hangar_incident") is True
    assert can_create(held, "operation") is False


def test_the_derived_permission_opens_an_operation():
    assert can_create(frozenset({"tickets.create.operation"}), "operation") is True


def test_a_derived_permission_still_opens_only_its_type():
    held = frozenset({"tickets.create.hangar_incident"})
    assert can_create(held, "hangar_incident") is True
    assert can_create(held, "expense") is False
    assert can_create(held, "operation") is False
