"""The name on the paper against the names in the catalog."""

import pytest

from app.utils.supplier_match import match_supplier

NAMES = {"hotel_plaza": "Hotel Plaza, C.A.", "jd": "J&D Oilfield", "aero": "Estación El Sol"}


@pytest.mark.parametrize(
    ("read", "code"),
    [
        ("HOTEL PLAZA C.A.", "hotel_plaza"),
        ("Hotel Plaza", "hotel_plaza"),
        ("ESTACION EL SOL S.R.L.", "aero"),
        ("Hotel Plaza Sucursal 2", None),
        ("Hotel", None),
        ("  ", None),
        ("...", None),
    ],
)
def test_only_the_same_name_matches(read, code):
    assert match_supplier(read, NAMES) == code


def test_two_suppliers_with_the_same_name_are_left_to_the_person():
    assert match_supplier("Taxi", {"a": "Taxi C.A.", "b": "TAXI"}) is None
