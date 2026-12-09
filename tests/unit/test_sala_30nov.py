"""Pure checks from the 30 Nov 2026 room: runway, INAC permit, reservation hour."""

from app.config.runway import blocked_airport, runway_message
from app.utils.airport_control import permit_problem, uncontrolled_points
from app.utils.reservation import (
    departure_slot,
    occupation,
    overlaps,
    passenger_busy_message,
    reservation_message,
)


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


def test_a_tail_stays_occupied_until_it_lands_and_a_later_hour_is_free():
    morning = occupation(
        {
            "date": "2026-12-20",
            "departure_time": "08:00",
            "destination_date": "2026-12-20",
            "destination_time": "12:00",
        }
    )
    during = occupation({"date": "2026-12-20", "departure_time": "10:00"})
    later = occupation({"date": "2026-12-20", "departure_time": "12:00"})
    same = occupation({"date": "2026-12-20", "departure_time": "11:15"})
    other = occupation({"date": "2026-12-20", "departure_time": "11:45"})
    assert morning is not None and during is not None and later is not None
    assert overlaps(morning, during)
    assert not overlaps(morning, later)
    assert same is not None and other is not None and overlaps(same, same)
    assert not overlaps(same, other)


def test_a_person_cannot_be_named_on_two_aircraft_at_the_same_time():
    text = passenger_busy_message(
        "Ana Pérez",
        "YV2528",
        "YV2528-001-26",
        {"date": "2026-12-20", "departure_time": "08:00"},
    )
    assert "Ana Pérez" in text
    assert "YV2528" in text
    assert "08:00" in text
