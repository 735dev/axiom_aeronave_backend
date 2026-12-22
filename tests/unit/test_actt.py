"""120 minutes are 2.0 ACTT: divide by 6, then multiply by 0.1."""

from app.utils.actt import actt_from_minutes, operated_minutes, stamp_actt


def test_two_hours_are_two_point_zero_from_the_route():
    assert operated_minutes({"departure_time": "08:00", "destination_time": "10:00"}) == 120
    assert actt_from_minutes(120) == "2.0"


def test_legacy_actual_clocks_still_count():
    assert operated_minutes({"actual_departure": "08:00", "actual_arrival": "10:00"}) == 120


def test_confirmed_actual_clocks_win_over_planned_route():
    assert (
        operated_minutes(
            {
                "departure_time": "09:00",
                "destination_time": "10:00",
                "actual_departure": "08:00",
                "actual_arrival": "11:00",
            }
        )
        == 180
    )


def test_midnight_is_a_valid_confirmed_arrival():
    from app.utils.actt import arrival_confirmed

    assert arrival_confirmed({"actual_arrival": "00:00"})
    assert not arrival_confirmed({"destination_time": "00:00"})
    assert (
        operated_minutes(
            {"actual_departure": "22:00", "actual_arrival": "00:00", "arrival_next_day": True}
        )
        == 120
    )


def test_each_six_minutes_are_one_tenth():
    assert actt_from_minutes(6) == "0.1"
    assert actt_from_minutes(90) == "1.5"
    assert actt_from_minutes(3) == "0.1"
    assert actt_from_minutes(2) == "0.0"


def test_a_tenth_past_an_exact_hour_rounds_half_up():
    # 190 minutes: 190 / 6 * 0.1 = 3.166…, shown as 3.2. The minutes stay exact.
    assert actt_from_minutes(190) == "3.2"


def test_crossing_midnight_counts_the_whole_block():
    payload = {
        "date": "2026-12-20",
        "departure_time": "22:00",
        "destination_date": "2026-12-21",
        "destination_time": "01:10",
    }
    assert operated_minutes(payload) == 190
    assert (
        operated_minutes(
            {
                "actual_departure": "22:00",
                "actual_arrival": "01:10",
                "arrival_next_day": True,
            }
        )
        == 190
    )


def test_an_earlier_arrival_without_the_next_day_is_not_a_block():
    assert operated_minutes({"actual_departure": "22:00", "actual_arrival": "01:10"}) is None


def test_stamp_writes_both_figures_and_clears_them_when_a_clock_goes_away():
    payload = {"departure_time": "08:00", "destination_time": "10:00"}
    stamp_actt(payload)
    assert payload["operated_minutes"] == 120 and payload["actt"] == "2.0"
    payload.pop("destination_time")
    stamp_actt(payload)
    assert "operated_minutes" not in payload and "actt" not in payload


def test_round_trip_excludes_the_wait_and_stamps_the_sum():
    payload = {
        "service_condition": ["round_trip"],
        "date": "2026-12-22",
        "departure_time": "09:00",
        "destination_date": "2026-12-22",
        "destination_time": "09:30",
        "return_date": "2026-12-22",
        "return_time": "13:00",
        "return_arrival_date": "2026-12-22",
        "return_arrival_time": "13:30",
    }
    stamp_actt(payload)
    assert payload["operated_minutes"] == 60 and payload["actt"] == "1.0"
    assert (
        operated_minutes(
            {**payload, "return_date": "2026-12-25", "return_arrival_date": "2026-12-25"}
        )
        == 60
    )
    assert (
        operated_minutes({**payload, "actual_departure": "08:55", "actual_arrival": "13:35"}) == 70
    )
    assert operated_minutes({**payload, "return_time": ""}) is None


def test_round_trip_counts_each_leg_crossing_midnight():
    assert (
        operated_minutes(
            {
                "date": "2026-12-22",
                "departure_time": "23:30",
                "destination_date": "2026-12-23",
                "destination_time": "00:30",
                "return_date": "2026-12-24",
                "return_time": "23:45",
                "return_arrival_date": "2026-12-25",
                "return_arrival_time": "00:15",
            }
        )
        == 90
    )


def test_a_stop_excludes_its_ground_time_and_requires_its_departure():
    payload = {
        "date": "2026-12-21",
        "departure_time": "09:00",
        "destination_time": "11:00",
        "stops": "SVAN 2026-12-21 09:30 @departureDate=2026-12-21 @departureTime=10:30",
    }
    stamp_actt(payload)
    assert payload["operated_minutes"] == 60 and payload["actt"] == "1.0"
    payload["stops"] = "SVAN 09:30"
    stamp_actt(payload)
    assert "operated_minutes" not in payload and "actt" not in payload


def test_a_flight_after_the_return_is_counted_from_its_own_departure():
    assert (
        operated_minutes(
            {
                "date": "2026-12-21",
                "departure_time": "09:00",
                "destination_time": "09:30",
                "return_time": "13:00",
                "return_arrival_time": "13:30",
                "stops": "SVBC 15:00 @after_return @startTime=14:30",
            }
        )
        == 90
    )


def test_route_confirmation_derives_midnight_from_dates_and_requires_all_points():
    from app.utils.actt import route_confirmation

    data = {
        "date": "2026-12-21",
        "departure_time": "23:00",
        "destination_date": "2026-12-22",
        "destination_time": "00:00",
        "service_condition": ["round_trip"],
        "return_date": "2026-12-22",
        "return_time": "22:00",
        "return_arrival_date": "2026-12-22",
        "return_arrival_time": "23:00",
    }
    assert route_confirmation(data) == {
        "actual_departure": "23:00",
        "actual_arrival": "23:00",
        "arrival_next_day": True,
    }
    assert operated_minutes(data) == 120
    assert route_confirmation({**data, "return_arrival_date": ""}) is None
    assert route_confirmation({**data, "stops": "SVAN 2026-12-21 23:30"}) is None
