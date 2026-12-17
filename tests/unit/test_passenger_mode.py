"""Counts and the named list do not describe the same flight at once."""

from datetime import date

from app.utils.passenger_mode import (
    age_group,
    age_on,
    landing_codes,
    landing_problem,
    write_people_counts,
)


def test_age_uses_the_birthday_against_the_departure_day():
    assert age_on(date(2008, 12, 12), date(2026, 12, 11)) == 17
    assert age_on(date(2008, 12, 11), date(2026, 12, 11)) == 18
    assert age_group(date(2010, 1, 1), date(2026, 12, 11)) == "minor"
    assert age_group(date(1990, 5, 1), date(2026, 12, 11)) == "adult"
    assert age_group(date(1966, 12, 11), date(2026, 12, 11)) == "senior"
    assert age_group(None, date(2026, 12, 11)) == "adult"


def test_the_list_replaces_typed_counts():
    payload = {
        "passengers_adults": 9,
        "passengers_minors": 9,
        "passengers_seniors": 9,
        "boarding": "SVBC 1 0 0",
    }
    write_people_counts(
        payload,
        [date(2015, 1, 1), date(1990, 1, 1), date(1950, 1, 1)],
        date(2026, 12, 11),
    )
    assert payload["passengers_minors"] == 1
    assert payload["passengers_adults"] == 1
    assert payload["passengers_seniors"] == 1
    assert payload["passengers"] == 3
    assert payload["boarding"] == ""


def test_a_stopover_picks_people_up_at_the_origin_or_a_stop():
    from app.utils.passenger_mode import boarding_problem, leg_value, pickup_codes

    payload = {"origin": "svmp", "destination": "SVMI", "stops": "SVBC 2026-12-20 09:00"}
    assert pickup_codes(payload) == ["SVMP", "SVBC"]
    assert boarding_problem(payload, "svbc") is None
    assert boarding_problem(payload, "SVMI") == "El aeropuerto donde se recoge no está en la ruta."
    assert leg_value("back", round_trip=True) == "back"
    assert leg_value("sideways", round_trip=True) == "both"
    assert leg_value("back", round_trip=False) is None


def test_getting_off_must_be_a_stop_or_the_destination():
    payload = {"destination": "SVMI", "stops": "SVBC 2026-12-20 09:00"}
    assert landing_codes(payload) == ["SVBC", "SVMI"]
    assert landing_problem(payload, "") is None
    assert landing_problem(payload, "svmi") is None
    assert landing_problem(payload, "MDPC") == "El aeropuerto donde se baja no está en la ruta."
