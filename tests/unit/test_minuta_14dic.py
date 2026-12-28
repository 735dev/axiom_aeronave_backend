"""14 Dec 2026: several services, a pernocta range, and a free tail in the gap."""

from datetime import datetime

from app.utils.person_identity import manifest_issue
from app.utils.reservation import aircraft_spans, overlaps
from app.utils.route_order import route_order_problem
from app.utils.service_rules import MIXED_DANGEROUS, MIXED_LOAD, service_problem


def test_people_and_cargo_share_a_flight_only_in_rav_91_without_dangerous_goods():
    both = {"service_type": ["passengers", "cargo"]}
    assert service_problem({**both, "regime": "rav_135"}) == ("service_type", MIXED_LOAD)
    assert service_problem(both) == ("service_type", MIXED_LOAD)
    assert service_problem({**both, "regime": "rav_91"}) is None
    assert service_problem({**both, "regime": "rav_91", "dangerous_goods": False}) is None
    assert service_problem({**both, "regime": "rav_91", "dangerous_goods": True}) == (
        "service_type",
        MIXED_DANGEROUS,
    )
    assert service_problem({"regime": "rav_91", "service_type": ["passengers", "mail"]}) is None
    assert service_problem(
        {"regime": "rav_135", "service_type": ["passengers"]}, passenger_count=0
    ) == (
        "service_type",
        "Este servicio lleva personas. Indica el nombre y el documento de cada una "
        "antes de crear el ticket.",
    )
    assert (
        service_problem({"regime": "rav_135", "service_type": ["cargo"]}, passenger_count=0) is None
    )


def test_the_tail_is_free_between_arrival_and_the_overnight():
    payload = {
        "date": "2026-12-18",
        "departure_time": "08:00",
        "destination_date": "2026-12-18",
        "destination_time": "10:00",
        "overnight_from": "2026-12-18",
        "overnight_from_time": "20:00",
        "overnight_until": "2026-12-19",
        "overnight_until_time": "07:00",
    }
    spans = aircraft_spans(payload)
    afternoon = (
        datetime(2026, 12, 18, 14, 0),
        datetime(2026, 12, 18, 16, 0),
    )
    night = (
        datetime(2026, 12, 18, 21, 0),
        datetime(2026, 12, 18, 22, 0),
    )
    assert not any(overlaps(span, afternoon) for span in spans)
    assert any(overlaps(span, night) for span in spans)
    held = {**payload, "exclusive_hold": True}
    assert any(overlaps(span, afternoon) for span in aircraft_spans(held))


def test_overnight_needs_an_end_after_the_start_and_after_arrival():
    base = {
        "date": "2026-12-18",
        "departure_time": "08:00",
        "destination_date": "2026-12-18",
        "destination_time": "10:00",
        "overnight_from": "2026-12-18",
        "overnight_until": "2026-12-17",
    }
    assert route_order_problem(base)[0] == "overnight_until"
    early = {**base, "overnight_from": "2026-12-17", "overnight_until": "2026-12-18"}
    assert route_order_problem(early)[0] == "overnight_from"


def test_a_venezuelan_minor_needs_a_birth_record():
    common = dict(
        full_name="Ana Pérez",
        nationality="Venezuela",
        birth_date=datetime(2016, 1, 1).date(),
        is_foreign=False,
        document="V12345678",
        passport_number=None,
        passport_expires_on=None,
        international=False,
        travel_on=datetime(2026, 12, 18).date(),
    )
    assert manifest_issue(**common) == "Un menor venezolano necesita la partida de nacimiento."
    assert manifest_issue(**common, birth_record="12345") is None
