"""120 minutes are 2.0 ACTT: divide by 6, then multiply by 0.1."""

from app.utils.actt import actt_from_minutes, operated_minutes, stamp_actt


def test_two_hours_are_two_point_zero():
    assert operated_minutes({"actual_departure": "08:00", "actual_arrival": "10:00"}) == 120
    assert actt_from_minutes(120) == "2.0"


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
        "actual_departure": "22:00",
        "actual_arrival": "01:10",
        "arrival_next_day": True,
    }
    assert operated_minutes(payload) == 190


def test_an_earlier_arrival_without_the_next_day_is_not_a_block():
    assert operated_minutes({"actual_departure": "22:00", "actual_arrival": "01:10"}) is None


def test_stamp_writes_both_figures_and_clears_them_when_a_clock_goes_away():
    payload = {"actual_departure": "08:00", "actual_arrival": "10:00"}
    stamp_actt(payload)
    assert payload["operated_minutes"] == 120 and payload["actt"] == "2.0"
    payload.pop("actual_arrival")
    stamp_actt(payload)
    assert "operated_minutes" not in payload and "actt" not in payload
