"""The operational catalogs are refreshed when the backend seeds an existing database."""

from types import SimpleNamespace

from app.scripts.init import catalog_needs_refresh, catalog_seed_values
import json


def test_an_old_tail_takes_the_real_sheet():
    current = SimpleNamespace(
        name="King Air 200", extra="king_air_200", sort_order=3, is_active=True
    )
    item = {"name": "King Air 300", "extra": "king_air_300", "sort_order": 3}
    assert catalog_needs_refresh("aircrafts", current, item)


def test_a_matching_airport_is_left_alone():
    current = SimpleNamespace(name="Maiquetía", extra="domestic", sort_order=1, is_active=True)
    item = {"name": "Maiquetía", "extra": "domestic", "sort_order": 1}
    assert not catalog_needs_refresh("airports", current, item)


def test_an_inactive_broker_is_turned_back_on():
    current = SimpleNamespace(name="360 Flight Support", extra=None, sort_order=1, is_active=False)
    item = {"name": "360 Flight Support", "sort_order": 1}
    assert catalog_needs_refresh("fuel_suppliers", current, item)


def test_other_catalogs_keep_an_administrator_edit():
    current = SimpleNamespace(name="Hielo", extra=None, sort_order=1, is_active=True)
    item = {"name": "Hielo y consumibles", "sort_order": 1}
    assert not catalog_needs_refresh("expense_concepts", current, item)


def test_a_renamed_brand_or_model_keeps_the_administrator_name():
    current = SimpleNamespace(
        name="Beechcraft King", extra="beechcraft", sort_order=1, is_active=True
    )
    item = {"name": "King Air 200", "extra": "beechcraft", "sort_order": 1}
    assert not catalog_needs_refresh("aircraft_brands", current, item)
    assert not catalog_needs_refresh("aircraft_models", current, item)


def test_airport_runway_capacity_remains_editable_after_seed():
    current = SimpleNamespace(
        name="Maiquetía", extra="domestic", sort_order=1, is_active=True, runway_length_m=3100
    )
    item = {"name": "Maiquetía", "extra": "domestic", "sort_order": 1, "runway_length_m": 3500}
    assert not catalog_needs_refresh("airports", current, item)


def test_aircraft_inactivation_survives_seed():
    current = SimpleNamespace(
        name="King Air 200", extra="king_air_200", sort_order=3, is_active=False
    )
    item = {"name": current.name, "extra": current.extra, "sort_order": 3}
    assert not catalog_needs_refresh("aircrafts", current, item)
    assert (
        catalog_seed_values("aircrafts", current, {**item, "name": "Beechcraft King Air"})[
            "is_active"
        ]
        is False
    )


def test_aircraft_grounding_and_expected_return_survive_seed():
    current = SimpleNamespace(
        name="YV2323",
        extra='{"status":"maintenance","expected_return":"2027-01-03","regime":"rav_91"}',
        sort_order=1,
        is_active=True,
    )
    seed = {
        "name": current.name,
        "extra": '{"status":"operational","expected_return":"","regime":"rav_91"}',
        "sort_order": 1,
    }
    assert not catalog_needs_refresh("aircraft_sheets", current, seed)
    seed["extra"] = '{"status":"operational","regime":"rav_91","serial":"123"}'
    result = json.loads(catalog_seed_values("aircraft_sheets", current, seed)["extra"])
    assert result == {
        "status": "maintenance",
        "expected_return": "2027-01-03",
        "regime": "rav_91",
        "serial": "123",
    }
