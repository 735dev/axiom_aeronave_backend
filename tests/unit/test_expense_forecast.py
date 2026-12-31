"""What a flight is expected to cost: never an invented price."""

from decimal import Decimal

from app.utils.expense_forecast import (
    PriceReference,
    Registered,
    build_forecast,
    forecast_summary,
    route_legs,
)

ROUTE = {"origin": "SVMI", "destination": "SVMG"}
BACK = {**ROUTE, "return_origin": "SVMG", "return_destination": "SVMI", "return_date": "2027-01-04"}


def line(forecast, concept):
    return next(item for item in forecast.lines if item.concept == concept)


def test_legs_follow_the_route():
    assert route_legs({}) == []
    assert route_legs(ROUTE) == ["SVMI-SVMG"]
    assert route_legs(BACK) == ["SVMI-SVMG", "SVMG-SVMI"]
    stops = "SVBC 2027-01-04 10:00\nSVVA 2027-01-04 15:00 @return"
    assert route_legs({**BACK, "stops": stops}) == [
        "SVMI-SVBC",
        "SVBC-SVMG",
        "SVMG-SVVA",
        "SVVA-SVMI",
    ]


def test_a_return_from_another_airport_does_not_invent_a_leg():
    assert route_legs({**BACK, "return_origin": "SVPR"}) == ["SVMI-SVMG", "SVPR-SVMI"]


def test_tows_are_quantity_by_price():
    forecast = build_forecast({"tow_count": 3, "tow_unit_price": 25})
    assert line(forecast, "towing").amount_base == Decimal("75.00")
    assert forecast.total_base == Decimal("75.00") and forecast.missing == []


def test_a_missing_price_is_said_and_the_reference_does_not_add_up():
    forecast = build_forecast({"tow_count": 3}, {"towing": PriceReference(Decimal("25"))})
    assert forecast.missing == ["towing"] and forecast.total_base == 0
    assert line(forecast, "towing").reference.amount_base == 25


def test_every_stop_pays_a_dosa():
    forecast = build_forecast({**BACK, "stops": "SVBC 2027-01-04 10:00"})
    assert line(forecast, "dosa").quantity == 3


def test_catering_of_the_fbo_arrives_in_its_invoice():
    ours = build_forecast({"catering": True, "catering_amount": 15})
    assert ours.total_base == 15
    fbo = build_forecast({"catering": True, "catering_amount": 15, "fbo_processed": True})
    assert line(fbo, "catering").state == "by_invoice" and fbo.total_base == 0


def test_prepaid_fuel_counts_liters_and_not_money():
    forecast = build_forecast({"planned_fuel": 500, "fuel_quantity": 570})
    fuel = line(forecast, "fuel")
    assert (fuel.quantity, fuel.state) == (570, "prepaid")
    assert forecast.total_base == 0 and forecast.missing == []


def test_the_summary_reads_like_a_person_wrote_it():
    payload = {**BACK, "tow_count": 3, "tow_unit_price": 25, "planned_fuel": 1570}
    assert forecast_summary("YV1-001-27", build_forecast(payload)) == (
        "YV1-001-27 · Previsto: 75 USD · 3 remolques × 25 USD · 2 DOSA sin monto · "
        "1.570 L de combustible prepagado"
    )


def test_garbage_is_not_a_quantity():
    for bad in (-1, 0, "x", True, None):
        assert build_forecast({"tow_count": bad, "tow_unit_price": 25}).lines == []


def test_what_was_really_spent_replaces_the_estimate():
    payload = {**BACK, "tow_count": 3, "tow_unit_price": 25}
    one = build_forecast(
        payload,
        registered={"towing": Registered(1, Decimal("80")), "dosa": Registered(1, Decimal("140"))},
    )
    assert line(one, "towing").state == "registered" and one.total_base == 220
    assert one.missing == ["dosa"], "one DOSA of two legs is still missing"
    both = build_forecast(payload, registered={"dosa": Registered(2, Decimal("300"))})
    assert both.missing == [] and both.total_base == 375


def test_who_may_not_see_amounts_only_knows_it_was_recorded():
    forecast = build_forecast(ROUTE, registered={"dosa": Registered(1)})
    assert line(forecast, "dosa").state == "registered" and forecast.total_base == 0
