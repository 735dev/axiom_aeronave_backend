"""The route is one sequence: origin, stops in order, destination, return."""

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from app.utils.route_order import flight_bounds, flight_title, route_order_problem
from app.utils.ticket_payload import visible_payload

ZONE = ZoneInfo("America/Caracas")


def test_a_stop_before_departure_is_refused():
    problem = route_order_problem(
        {
            "date": "2026-12-20",
            "departure_time": "10:00",
            "stops": "SVBC 2026-12-20 09:00",
            "destination_date": "2026-12-20",
            "destination_time": "12:00",
        }
    )
    assert problem == ("stops", "Esa fecha queda antes del tramo anterior.")


def test_two_points_at_the_same_minute_clash():
    problem = route_order_problem(
        {
            "date": "2026-12-20",
            "departure_time": "10:00",
            "destination_date": "2026-12-20",
            "destination_time": "10:00",
        }
    )
    assert problem is not None
    assert problem[0] == "destination_date"
    assert "coinciden" in problem[1]


def test_the_return_cannot_land_where_it_leaves():
    problem = route_order_problem(
        {
            "date": "2026-12-20",
            "departure_time": "08:00",
            "destination": "PZO",
            "destination_date": "2026-12-20",
            "destination_time": "13:00",
            "return_date": "2026-12-21",
            "return_time": "09:00",
            "return_destination": "PZO",
        }
    )
    assert problem is not None
    assert problem[0] == "return_destination"


def test_the_return_can_leave_from_another_airport_and_land_at_the_outbound_destination():
    assert (
        route_order_problem(
            {
                "date": "2026-12-20",
                "departure_time": "08:00",
                "destination": "PZO",
                "destination_date": "2026-12-20",
                "destination_time": "13:00",
                "return_origin": "SVBC",
                "return_date": "2026-12-21",
                "return_time": "09:00",
                "return_destination": "PZO",
            }
        )
        is None
    )


def test_an_overnight_before_arrival_is_refused():
    problem = route_order_problem(
        {
            "date": "2026-12-20",
            "departure_time": "08:00",
            "destination_date": "2026-12-20",
            "destination_time": "13:00",
            "overnight_date": "2026-12-19",
        }
    )
    assert problem == ("overnight_date", "La fecha en el sitio queda antes de llegar al destino.")


def test_ordered_stops_and_a_later_return_pass():
    assert (
        route_order_problem(
            {
                "date": "2026-12-20",
                "departure_time": "08:00",
                "stops": "SVBC 2026-12-20 09:30\nSVMG 2026-12-20 11:00",
                "destination_date": "2026-12-20",
                "destination_time": "13:00",
                "return_date": "2026-12-21",
                "return_time": "09:00",
            }
        )
        is None
    )


def test_a_stop_without_a_time_stays_on_the_day():
    assert (
        route_order_problem(
            {"date": "2026-12-20", "departure_time": "08:00", "stops": "SVBC 2026-12-20"}
        )
        is None
    )


def test_an_airport_only_stop_is_allowed_until_times_are_set():
    assert (
        route_order_problem(
            {
                "date": "2026-12-20",
                "departure_time": "08:00",
                "stops": "SVBC",
                "destination": "PZO",
            }
        )
        is None
    )


def test_an_operation_without_an_arrival_still_opens():
    assert (
        route_order_problem({"date": "2026-12-20", "departure_time": "08:00", "destination": "PZO"})
        is None
    )


def test_the_approximate_arrival_cannot_precede_the_return_departure():
    problem = route_order_problem(
        {
            "date": "2026-12-20",
            "departure_time": "08:00",
            "destination_date": "2026-12-20",
            "destination_time": "13:00",
            "return_date": "2026-12-21",
            "return_time": "09:00",
            "return_arrival_date": "2026-12-21",
            "return_arrival_time": "08:00",
        }
    )
    assert problem == ("return_arrival_date", "Esa fecha queda antes del tramo anterior.")


def test_the_calendar_window_ends_when_they_land():
    _start, end = flight_bounds(
        {
            "date": "2026-12-20",
            "departure_time": "08:00",
            "return_date": "2026-12-21",
            "return_time": "09:00",
            "return_arrival_date": "2026-12-21",
            "return_arrival_time": "11:30",
        },
        ZONE,
    )
    assert end == datetime(2026, 12, 21, 11, 30, tzinfo=ZONE)


def test_the_calendar_window_uses_the_return_when_it_exists():
    start, end = flight_bounds(
        {
            "date": "2026-12-20",
            "departure_time": "08:00",
            "destination_date": "2026-12-20",
            "destination_time": "10:00",
            "return_date": "2026-12-21",
            "return_time": "18:00",
        },
        ZONE,
    )
    assert start == datetime(2026, 12, 20, 8, 0, tzinfo=ZONE)
    assert end == datetime(2026, 12, 21, 18, 0, tzinfo=ZONE)


def test_the_flight_title_names_the_route():
    assert flight_title("YV2323-001-26", {"origin": "SVMI", "destination": "PZO"}) == (
        "Vuelo YV2323-001-26 · SVMI → PZO"
    )


def test_a_pilot_still_reads_the_route_and_the_people_count():
    fields = [
        SimpleNamespace(
            key="origin", step_code=None, edit_permission="operations.request", view_permission=None
        ),
        SimpleNamespace(
            key="date", step_code=None, edit_permission="operations.request", view_permission=None
        ),
        SimpleNamespace(
            key="passengers",
            step_code=None,
            edit_permission="operations.request",
            view_permission=None,
        ),
        SimpleNamespace(
            key="captain",
            step_code="requirements",
            edit_permission="operations.crew",
            view_permission=None,
        ),
        SimpleNamespace(
            key="tow_legs",
            step_code="ground",
            edit_permission="operations.ground",
            view_permission=None,
        ),
    ]
    seen = visible_payload(
        {
            "origin": "SVMI",
            "date": "2026-12-20",
            "passengers": 3,
            "captain": "Ana",
            "tow_legs": ["hangar_platform"],
        },
        fields,
        frozenset({"operations.crew"}),
        sees_full=False,
        own_steps={"requirements"},
    )
    assert seen["origin"] == "SVMI"
    assert seen["passengers"] == 3
    assert seen["captain"] == "Ana"
    assert "tow_legs" not in seen


def test_stops_are_validated_in_the_selected_part_of_the_flight():
    from app.utils.reservation import aircraft_spans, occupation
    from app.utils.route_order import parse_stops

    data = {
        "date": "2026-12-20",
        "departure_time": "08:00",
        "destination": "PZO",
        "destination_date": "2026-12-20",
        "destination_time": "10:00",
        "return_date": "2026-12-20",
        "return_time": "12:00",
        "return_destination": "SVCS",
        "return_arrival_date": "2026-12-20",
        "return_arrival_time": "14:00",
        "stops": "SVBC 09:00\nSVSA 11:00 @after_destination\nSVMI 13:00 @return\nSVMC 15:00 @after_return",
    }
    assert [row["position"] for row in parse_stops(data["stops"])] == [
        "outbound",
        "after_destination",
        "return",
        "after_return",
    ]
    assert route_order_problem(data) is None
    assert (
        route_order_problem({**data, "stops": data["stops"].replace("15:00", "13:00")})[0]
        == "stops"
    )
    assert (
        route_order_problem({**data, "stops": data["stops"].replace("11:00", "09:30")})[0]
        == "stops"
    )
    expected_end = datetime(2026, 12, 20, 15, 0)
    assert occupation(data)[1] == expected_end
    assert aircraft_spans(data)[0][1] == expected_end
    assert flight_bounds(data, ZONE)[1] == expected_end.replace(tzinfo=ZONE)
