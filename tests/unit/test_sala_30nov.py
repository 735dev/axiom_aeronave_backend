"""Pure checks from the 30 Nov 2026 room: runway, INAC permit, reservation hour."""

from app.config.runway import blocked_airport, runway_message
from app.utils.airport_control import permit_problem, uncontrolled_points
from app.utils.reservation import departure_slot, reservation_message


def test_the_king_cannot_use_paramillo_or_anaco():
    assert blocked_airport("YV2822", ["SVMI", "SVPM"]) == "SVPM"
    assert blocked_airport("yv2822", ["SVAN"]) == "SVAN"
    assert blocked_airport("YV3143", ["SVPM", "SVAN"]) is None
    assert blocked_airport("YV2822", ["SVMI"]) is None
    assert "Paramillo" in runway_message("YV2822", "SVPM")


def test_an_uncontrolled_airport_needs_the_permit_number():
    points = uncontrolled_points(["SVMI", "SVTU"], {"SVMI": "controlled", "SVTU": "uncontrolled"})
    assert points == ["SVTU"]
    assert permit_problem({"inac_permit": True}, points)
    assert permit_problem({"inac_permit": True, "inac_permit_number": "INAC-1"}, points) is None
    assert permit_problem({}, []) is None


def test_the_hour_ignores_a_missing_zero_and_rejects_a_day_without_an_hour():
    assert departure_slot("9:30") == "09:30"
    assert departure_slot("09:30") == "09:30"
    assert departure_slot("") is None
    assert "10:00" in reservation_message("YV2323", "2026-12-02", "10:00", "YV2323-001-26")
