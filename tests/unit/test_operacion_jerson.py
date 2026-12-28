"""Operation rules: regime map, permits, return airport, date and the uncontrolled warning."""

import json
from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from app.integrations.blackbox.naming import document_type_for
from app.schemas.catalog import CatalogItemCreate
from app.utils.operation_rules import (
    ANIMAL_PERMIT,
    INAC_ATTACHMENT,
    PAST_DATE,
    REGIME_MISMATCH,
    RETURN_AIRPORT,
    UNCONTROLLED_MESSAGE,
    apply_uncontrolled_hit,
    caracas_today,
    document_problem,
    operation_points,
    past_operation_date,
    regime_service_problem,
    return_airport_problem,
    route_is_uncontrolled,
)
from app.utils.seed_loader import load_seeds

BOTH = ["rav_91", "rav_135"]
TAXI = ["rav_135"]


def _regimes() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for item in load_seeds().catalogs["service_types"]:
        found[item["code"]] = json.loads(item["extra"])["regimes"]
    return found


def _extras() -> dict[str, str]:
    return {item["code"]: item["extra"] for item in load_seeds().catalogs["service_types"]}


def test_seed_regimes_and_the_cosas_option():
    regimes = _regimes()
    assert regimes["passengers"] == BOTH
    assert regimes["baggage"] == BOTH
    assert regimes["cargo"] == BOTH
    assert regimes["live_animals"] == BOTH
    assert regimes["mail"] == TAXI
    assert regimes["cargo_mail"] == TAXI
    assert regimes["on_demand"] == TAXI
    assert regimes["ambulance"] == TAXI
    assert regimes["valuables"] == TAXI
    assert regimes["combined"] == TAXI
    operation = next(item for item in load_seeds().ticket_types if item["code"] == "operation")
    fields = {field["key"]: field for field in operation["fields"]}
    options = fields["service_type"]["options"]
    assert {"value": "baggage", "label": "Cosas"} in options
    assert fields["service_type"]["type"] == "checkbox_group"
    assert fields["return_airport"]["catalog"] == "airports"
    assert fields["return_airport"]["required"] is False
    assert fields["animal_permit"]["type"] == "file"
    assert fields["inac_permit_file"]["type"] == "file"
    lengths = {
        item["code"]: item["runway_length_m"]
        for item in load_seeds().catalogs["airports"]
        if item.get("runway_length_m")
    }
    assert lengths["SVMI"] == 3500 and lengths["SVRS"] == 840


def test_the_regime_rejects_a_service_it_does_not_list():
    extras = _extras()
    assert (
        regime_service_problem(
            {"regime": "rav_91", "service_type": ["baggage", "live_animals"]}, extras
        )
        is None
    )
    assert (
        regime_service_problem(
            {"regime": "rav_135", "service_type": ["passengers", "ambulance"]}, extras
        )
        is None
    )
    assert regime_service_problem({"regime": "rav_91", "service_type": ["mail"]}, extras) == (
        "service_type",
        REGIME_MISMATCH,
    )
    assert regime_service_problem(
        {"regime": "rav_91", "service_type": ["on_demand", "valuables"]}, extras
    ) == ("service_type", REGIME_MISMATCH)
    assert regime_service_problem({"service_type": ["mail"]}, extras) is None
    assert regime_service_problem({"regime": "rav_91", "service_type": ["unknown"]}, {}) is None


def test_live_animals_need_one_permit_and_inac_needs_another():
    animals = {"service_type": ["live_animals"]}
    assert document_problem(animals, animal_files=0, inac_files=0, child_inac=False) == (
        "animal_permit",
        ANIMAL_PERMIT,
    )
    assert document_problem(animals, animal_files=2, inac_files=0, child_inac=False) == (
        "animal_permit",
        ANIMAL_PERMIT,
    )
    assert document_problem(animals, animal_files=1, inac_files=0, child_inac=False) is None
    marked = {"inac_permit": True}
    assert document_problem(marked, animal_files=1, inac_files=0, child_inac=False) == (
        "inac_permit_file",
        INAC_ATTACHMENT,
    )
    assert document_problem(marked, animal_files=0, inac_files=1, child_inac=False) is None
    assert document_problem({}, animal_files=0, inac_files=0, child_inac=True) == (
        "inac_permit_file",
        INAC_ATTACHMENT,
    )
    both = {"service_type": ["live_animals"], "inac_permit": True}
    assert document_problem(both, animal_files=1, inac_files=0, child_inac=False)[0] == (
        "inac_permit_file"
    )
    assert document_type_for("operation", "animal_permit") == "permiso_animales"
    assert document_type_for("operation", "inac_permit_file") == "permiso_inac_adjunto"
    assert document_type_for("inac_permit", "approval") == "permiso_inac"


def test_return_airport_is_optional_and_only_on_a_private_round_trip():
    assert return_airport_problem({"regime": "rav_91", "service_condition": ["round_trip"]}) is None
    ok = {
        "regime": "rav_91",
        "service_condition": ["round_trip"],
        "return_airport": "SVBC",
        "origin": "SVMI",
        "destination": "PZO",
    }
    assert return_airport_problem(ok) is None
    assert "SVBC" in operation_points(ok)
    taxi = {**ok, "regime": "rav_135"}
    assert return_airport_problem(taxi) == ("return_airport", RETURN_AIRPORT)
    one_way = {"regime": "rav_91", "service_condition": ["drop_off"], "return_airport": "SVBC"}
    assert return_airport_problem(one_way) == ("return_airport", RETURN_AIRPORT)


def test_an_operation_cannot_be_saved_before_today_in_caracas():
    today = date(2026, 12, 16)
    assert past_operation_date({"date": "2026-12-16"}, today) is None
    assert past_operation_date({"date": "2026-12-17"}, today) is None
    assert past_operation_date({"date": "2026-12-15"}, today) == ("date", PAST_DATE)
    # 02:30 UTC is still the 15th in Caracas (UTC-4).
    late = datetime(2026, 12, 16, 2, 30, tzinfo=timezone.utc)
    assert caracas_today(late) == date(2026, 12, 15)
    assert caracas_today(datetime(2026, 12, 16, 5, 0, tzinfo=timezone.utc)) == date(2026, 12, 16)


def test_an_uncontrolled_airport_warns_and_does_not_block():
    controls = {"SVMI": "controlled", "SVTU": "uncontrolled"}
    payload = {"origin": "SVTU", "destination": "SVMI", "return_airport": "SVTU"}
    assert route_is_uncontrolled(payload, controls) is True
    assert route_is_uncontrolled({"origin": "SVMI", "destination": "PZO"}, controls) is False
    hits, new = apply_uncontrolled_hit([], [], [], True)
    assert hits == new
    assert hits[0]["message"] == UNCONTROLLED_MESSAGE
    assert hits[0]["action"] == "warn"
    again, fresh = apply_uncontrolled_hit([], [], hits, True)
    assert again == hits and fresh == []
    cleared, _gone = apply_uncontrolled_hit(hits, [], hits, False)
    assert cleared == []


def test_runway_length_is_optional_metres():
    bare = CatalogItemCreate(catalog="airports", name="Pista corta")
    assert bare.runway_length_m is None
    measured = CatalogItemCreate(catalog="airports", name="Maiquetía", runway_length_m=3500)
    assert measured.runway_length_m == 3500
    with pytest.raises(ValidationError):
        CatalogItemCreate(catalog="airports", name="Maiquetía", runway_length_m=0)
    with pytest.raises(ValidationError):
        CatalogItemCreate(catalog="airports", name="Maiquetía", runway_length_m=-10)
