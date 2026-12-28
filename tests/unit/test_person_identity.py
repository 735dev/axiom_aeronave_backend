from datetime import date

from app.utils.person_identity import (
    clean_flight_status,
    compose_documents,
    keep_document_files,
    completed_years,
    disability_issue,
    disability_note_for,
    manifest_issue,
    may_mark_manifest,
    prepare_client,
    roster_counts,
)

BORN = date(1990, 1, 1)
EXPIRES = date(2030, 1, 1)


def issue(**extra):
    base = dict(
        full_name="Ana Pérez",
        nationality="VE",
        birth_date=BORN,
        is_foreign=False,
        document="V12345678",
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
    assert issue(is_foreign=True, document="", passport_number="AB123456") is None


def test_an_international_flight_needs_passport_number_and_expiry_for_everyone():
    assert "pasaporte" in issue(international=True)
    assert "vencimiento" in issue(international=True, passport_number="AB123456")
    assert (
        issue(international=True, passport_number="AB123456", passport_expires_on=EXPIRES) is None
    )


def test_a_passport_must_still_be_valid_on_the_trip():
    trip = date(2026, 8, 19)
    expired = issue(
        international=True,
        passport_number="AB123456",
        passport_expires_on=date(2026, 8, 18),
        travel_on=trip,
    )
    assert expired is not None and "18/08/2026" in expired and "19/08/2026" in expired
    assert (
        issue(
            international=True,
            passport_number="AB123456",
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
        passport_number="AB123456",
        travel_on=trip,
    )
    assert missing is not None and "vencimiento" in missing
    expired = issue(
        is_foreign=True,
        nationality="Colombia",
        document="",
        passport_number="AB123456",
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


def test_the_18th_birthday_is_already_an_adult_day():
    born = date(2008, 12, 16)
    assert completed_years(born, date(2026, 12, 15)) == 17
    assert completed_years(born, date(2026, 12, 16)) == 18
    minor = issue(birth_date=born, travel_on=date(2026, 12, 15))
    assert minor is not None and "partida" in minor
    assert issue(birth_date=born, travel_on=date(2026, 12, 16)) is None


def test_under_ten_uses_a_birth_record_and_not_a_cedula():
    born = date(2017, 6, 1)
    trip = date(2026, 12, 16)
    missing = issue(birth_date=born, document="", travel_on=trip)
    assert missing is not None and "partida" in missing and "cédula" in missing
    assert issue(birth_date=born, document="", birth_record="PN-9", travel_on=trip) is None
    turned = issue(birth_date=date(2016, 12, 16), document="", travel_on=date(2026, 12, 16))
    assert turned is not None and "cédula" in turned


def test_a_minor_who_does_not_travel_with_parents_needs_a_notarized_permit():
    born = date(2014, 1, 1)
    trip = date(2026, 12, 16)
    blocked = issue(
        birth_date=born,
        birth_record="PN-1",
        travel_on=trip,
        travels_with_parents=False,
    )
    assert blocked is not None and "notariado" in blocked
    assert (
        issue(
            birth_date=born,
            birth_record="PN-1",
            travel_on=trip,
            travels_with_parents=False,
            notarized_permit="NOT-8",
        )
        is None
    )
    assert (
        issue(birth_date=born, birth_record="PN-1", travel_on=trip, travels_with_parents=True)
        is None
    )


def test_a_cedula_is_six_to_nine_digits_and_a_passport_is_any_country():
    assert issue(document="V123") == "La cédula es de 6 a 9 números."
    assert issue(document="E998877") is None
    assert issue(is_foreign=True, document="", passport_number="243") == (
        "El pasaporte es de 6 a 12 letras o números."
    )
    assert issue(is_foreign=True, document="", passport_number="col 445566") is None


def test_a_person_keeps_more_than_one_document_and_disability_only_when_marked():
    problem, documents = compose_documents(
        document="V-1",
        passport_number="AB1",
        birth_record=None,
        notarized_permit=None,
        documents=[{"kind": "other", "number": "Carta 3", "label": "Carta"}],
    )
    assert problem is None
    assert [item["kind"] for item in documents] == ["other", "cedula", "passport"]
    assert disability_note_for(False, "visual") is None
    assert disability_note_for(True, " visual ") == "visual"
    assert disability_issue(True, "  ")
    assert disability_issue(False, "") is None


def test_saving_the_number_keeps_the_archived_scan():
    kept = keep_document_files(
        [
            {"kind": "cedula", "number": "V27234371"},
            {"kind": "passport", "number": "2654654121"},
        ],
        [
            {"kind": "cedula", "number": "V27234371", "file_name": "abc.pdf"},
            {"kind": "passport", "number": "scan.jpg", "file_name": "def.jpg"},
        ],
    )
    assert kept[0]["file_name"] == "abc.pdf"
    assert kept[1]["file_name"] == "def.jpg"


def test_only_pilot_and_copilot_mark_the_manifest_and_fitness_is_fit_or_unfit():
    assert may_mark_manifest("pilot") and may_mark_manifest("copilot")
    assert not may_mark_manifest("operations")
    assert clean_flight_status(None) == (None, "fit")
    assert clean_flight_status("unfit") == (None, "unfit")
    assert clean_flight_status("grounded")[0]


def test_the_roster_counts_adults_and_minors_from_the_birth_date():
    day = date(2026, 12, 16)
    counts = roster_counts([date(2000, 1, 1), date(2008, 12, 16), date(2008, 12, 17), None], day)
    assert counts == {"total": 4, "adults": 3, "minors": 1}


def test_a_new_client_may_carry_its_own_code():
    from app.exceptions.admin import AdminError
    from app.schemas.client import ClientBody
    from app.services.client_service import clean_client_code

    body = ClientBody(
        full_name="Ana",
        kind="natural",
        document_type="cedula",
        document_number="V1",
        code="tv-1",
    )
    assert body.code == "tv-1"
    blank = ClientBody(
        full_name="Ana", kind="natural", document_type="cedula", document_number="V1"
    )
    assert blank.code is None
    assert clean_client_code("  tv-1 ") == "TV-1"
    assert clean_client_code("") is None
    try:
        clean_client_code("con espacio")
    except AdminError as exc:
        assert exc.field == "code"
    else:
        raise AssertionError("a code with a space must be rejected")


def test_a_natural_client_uses_cedula_or_passport():
    assert (
        prepare_client(
            kind="natural", document_type="cedula", document_number="V-1", passport_number=None
        )[0]
        is None
    )
    problem, cleaned = prepare_client(
        kind="natural", document_type="passport", document_number="AB1", passport_number=None
    )
    assert problem is None and cleaned["passport_number"] == "AB1"
    assert prepare_client(
        kind="natural", document_type="rif", document_number="J1", passport_number=None
    )[0]
