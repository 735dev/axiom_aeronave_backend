"""Published runway figures and the passenger seats on the sheet."""

from app.config.runway import blocked_airport, required_runway_m, runway_message
from app.utils.capacity import seat_limit, seat_message
from app.utils.model_link import resolve_aircraft_extra


def test_the_king_is_blocked_at_paramillo_by_length_and_at_anaco_by_the_room():
    assert blocked_airport("YV2822", ["SVMI", "SVPM"], "king_air_300") == "SVPM"
    assert blocked_airport("YV2822", ["SVAN"]) == "SVAN"
    assert "Paramillo" in runway_message("YV2822", "SVPM")
    assert required_runway_m("king_air_300", 3313) == 1128
    assert required_runway_m("king_air_300", 17) == 756


def test_los_roques_and_the_cheyenne_stay_open():
    assert blocked_airport("YV2822", ["SVRS"], "king_air_300") is None
    assert blocked_airport("YV3143", ["SVPM", "SVAN", "SVRS"], "pa_31t") is None
    assert blocked_airport("YV2323", ["SVPM"], "king_air_200") is None


def test_an_unknown_airport_is_not_blocked_by_a_guess():
    assert blocked_airport("YV2822", ["ZZZZ"], "king_air_300") is None


def test_sheet_seats_use_the_first_number():
    king = '{"pax": "8 + 1 en el compartimento de carga"}'
    cheyenne = '{"pax": "6 + 2 de los pilotos"}'
    assert seat_limit(king) == 8
    assert seat_limit(cheyenne) == 6
    assert seat_limit("") is None
    assert seat_limit('{"pax": ""}') is None
    assert "admite 8" in seat_message("YV2822", 9, 8)
    assert "manifiesto" in seat_message("YV2822", 9, 8, manifest=True)


def test_a_blank_model_update_keeps_the_one_already_stored():
    assert resolve_aircraft_extra("king_air_300", "", sent=True) == "king_air_300"
    assert resolve_aircraft_extra("king_air_300", "pa_31t", sent=True) == "pa_31t"
    assert resolve_aircraft_extra(None, "", sent=True) is None
