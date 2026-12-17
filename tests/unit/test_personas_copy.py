"""Visible copy says personas. Codes stay."""

from app.scripts.apply_personas_copy import rewrite
from app.utils.capacity import seat_message
from app.utils.service_rules import NEED_PEOPLE


def test_phrases_become_personas_without_doubling_the_ending():
    assert rewrite("Pasajeros") == "Personas"
    assert rewrite("Manifiesto de pasajeros") == "Manifiesto de personas"
    assert rewrite("Más de 19 pasajeros sale de la RAV 135") == (
        "Más de 19 personas sale de la RAV 135"
    )
    assert rewrite("asientos de pasajeros") == "asientos de personas"
    assert rewrite("pasajeros") == "personas"
    assert "personass" not in (rewrite("pasajeros") or "")
    assert rewrite("passengers") == "passengers"


def test_service_and_seat_messages_say_personas():
    assert "personas" in NEED_PEOPLE
    assert "pasajeros" not in NEED_PEOPLE
    assert "admite 8 personas" in seat_message("YV2822", 9, 8)
