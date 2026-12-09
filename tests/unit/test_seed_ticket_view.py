from app.scripts.init import seeded_ticket_view


def test_a_role_created_before_the_flag_stops_seeing_the_whole_ticket():
    assert seeded_ticket_view(True, {"sees_full_ticket": False}) is False


def test_an_unchanged_flag_and_a_role_without_one_are_left_alone():
    assert seeded_ticket_view(False, {"sees_full_ticket": False}) is None
    assert seeded_ticket_view(True, {"code": "operations"}) is None
