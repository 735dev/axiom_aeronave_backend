from datetime import date

from app.utils.person_identity import manifest_issue, prepare_client


BORN = date(1990, 1, 1)
EXPIRES = date(2030, 1, 1)


def issue(**extra):
    base = dict(
        full_name="Ana Pérez",
        nationality="VE",
        birth_date=BORN,
        is_foreign=False,
        document="V123",
        passport_number=None,
        passport_expires_on=None,
        international=False,
    )
    base.update(extra)
    return manifest_issue(**base)


def test_a_national_on_a_domestic_flight_needs_only_a_cedula():
    assert issue() is None
    assert "cédula" in issue(document="")


def test_a_foreign_person_needs_a_passport_number():
    assert issue(is_foreign=True, document="", passport_number=None)
    assert issue(is_foreign=True, document="", passport_number="AB123") is None


def test_an_international_flight_needs_passport_number_and_expiry_for_everyone():
    assert "pasaporte" in issue(international=True)
    assert "vencimiento" in issue(international=True, passport_number="AB123")
    assert (
        issue(international=True, passport_number="AB123", passport_expires_on=EXPIRES) is None
    )


def test_a_passport_must_still_be_valid_on_the_trip():
    trip = date(2026, 8, 19)
    expired = issue(
        international=True,
        passport_number="AB123",
        passport_expires_on=date(2026, 8, 18),
        travel_on=trip,
    )
    assert expired is not None and "18/08/2026" in expired and "19/08/2026" in expired
    assert (
        issue(
            international=True,
            passport_number="AB123",
            passport_expires_on=trip,
            travel_on=trip,
        )
        is None
    )
    assert issue(passport_expires_on=date(2026, 8, 18), travel_on=trip) is None


def test_a_venezuelan_cedula_ignores_an_old_passport_on_a_domestic_flight():
    trip = date(2026, 12, 11)
    assert (
        issue(
            nationality="Venezuela",
            passport_number="233123131",
            passport_expires_on=date(2026, 12, 3),
            travel_on=trip,
        )
        is None
    )


def test_a_foreigner_needs_a_passport_that_covers_the_domestic_trip():
    trip = date(2026, 12, 11)
    missing = issue(
        is_foreign=True,
        nationality="Colombia",
        document="",
        passport_number="AB123",
        travel_on=trip,
    )
    assert missing is not None and "vencimiento" in missing
    expired = issue(
        is_foreign=True,
        nationality="Colombia",
        document="",
        passport_number="AB123",
        passport_expires_on=date(2026, 12, 3),
        travel_on=trip,
    )
    assert expired is not None and "03/12/2026" in expired and "11/12/2026" in expired


def test_name_nationality_and_birth_date_are_always_required():
    assert issue(full_name="  ")
    assert issue(nationality="")
    assert issue(birth_date=None)


def test_a_legal_client_is_a_rif_without_a_passport():
    problem, cleaned = prepare_client(
        kind="legal", document_type="rif", document_number="J-12345678-9", passport_number=None
    )
    assert problem is None and cleaned["passport_number"] is None
    assert prepare_client(
        kind="legal", document_type="cedula", document_number="V1", passport_number=None
    )[0]
    assert prepare_client(
        kind="legal", document_type="rif", document_number="J1", passport_number="P1"
    )[0]


def test_a_natural_client_uses_cedula_or_passport():
    assert prepare_client(
        kind="natural", document_type="cedula", document_number="V-1", passport_number=None
    )[0] is None
    problem, cleaned = prepare_client(
        kind="natural", document_type="passport", document_number="AB1", passport_number=None
    )
    assert problem is None and cleaned["passport_number"] == "AB1"
    assert prepare_client(
        kind="natural", document_type="rif", document_number="J1", passport_number=None
    )[0]
