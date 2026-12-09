"""A child ticket keeps a fact the parent flight already recorded."""

from app.utils.parent_facts import inherit_parent_facts


def test_a_blank_permit_takes_the_operation_scope():
    body = inherit_parent_facts(
        {"scope", "submitted_at"},
        {},
        {"scope", "origin"},
        {"scope": "international"},
    )
    assert body["scope"] == "international"


def test_a_chosen_scope_is_kept():
    body = inherit_parent_facts(
        {"scope"},
        {"scope": "domestic"},
        {"scope"},
        {"scope": "international"},
    )
    assert body["scope"] == "domestic"


def test_a_report_takes_the_real_departure_and_ignores_other_facts():
    body = inherit_parent_facts(
        {"actual_departure", "description"},
        {"description": "Falla de bomba"},
        {"actual_departure", "failure_description"},
        {"actual_departure": "08:15", "failure_description": "Otra falla"},
    )
    assert body["actual_departure"] == "08:15"
    assert body["description"] == "Falla de bomba"


def test_an_empty_parent_fact_is_left_blank():
    body = inherit_parent_facts({"scope"}, {}, {"scope"}, {"scope": "  "})
    assert body == {}
