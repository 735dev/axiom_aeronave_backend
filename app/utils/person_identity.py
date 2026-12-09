"""Identity rules for a client and for a person on a manifest.

A Venezuelan is identified by cédula and can fly inside the country without a
passport. A foreigner needs a passport that covers the last day of the trip.
An international operation also needs that passport for every person, including
Venezuelans. The directory does not know the flight, so expiry stays optional there.
"""

from __future__ import annotations

from datetime import date

from app.utils.passengers import normalize_document

KIND_NATURAL = "natural"
KIND_LEGAL = "legal"
DOC_CEDULA = "cedula"
DOC_RIF = "rif"
DOC_PASSPORT = "passport"


def person_document_key(document: str | None, passport_number: str | None) -> str:
    """Comparable identity: the cédula when there is one, otherwise the passport."""
    return normalize_document(document or "") or normalize_document(passport_number or "")


def client_document_key(document_type: str, document_number: str) -> str:
    return f"{document_type}:{normalize_document(document_number)}"


def travel_day(payload: dict | None) -> date | None:
    """The last day of the trip. The passport has to be valid through that day."""
    found: list[date] = []
    for key in ("date", "destination_date", "return_date"):
        raw = (payload or {}).get(key)
        if not isinstance(raw, str) or not raw.strip():
            continue
        try:
            found.append(date.fromisoformat(raw.strip()[:10]))
        except ValueError:
            continue
    return max(found) if found else None


def _shown(day: date) -> str:
    return day.strftime("%d/%m/%Y")


def _venezuelan(nationality: str | None) -> bool:
    return (nationality or "").strip().casefold() in {"ve", "ven", "venezuela"}


def passport_must_cover(*, is_foreign: bool, nationality: str | None, international: bool) -> bool:
    """True when this person cannot travel on the cédula alone."""
    if international or is_foreign:
        return True
    nation = (nationality or "").strip()
    if not nation:
        return False
    return not _venezuelan(nation)


def manifest_issue(
    *,
    full_name: str,
    nationality: str | None,
    birth_date: date | None,
    is_foreign: bool,
    document: str | None,
    passport_number: str | None,
    passport_expires_on: date | None,
    international: bool,
    travel_on: date | None = None,
) -> str | None:
    if not (full_name or "").strip():
        return "Cada persona necesita nombre."
    if not (nationality or "").strip():
        return "Cada persona necesita nacionalidad."
    if birth_date is None:
        return "Cada persona necesita fecha de nacimiento."
    cedula = (document or "").strip()
    passport = (passport_number or "").strip()
    if not is_foreign and not cedula:
        return "Una persona nacional necesita cédula."
    if is_foreign and not passport:
        return "Una persona extranjera necesita número de pasaporte."
    if international and not passport:
        return "En un vuelo internacional cada persona necesita número de pasaporte."
    if international and passport_expires_on is None:
        return "En un vuelo internacional cada persona necesita la fecha de vencimiento del pasaporte."
    if passport_expires_on is not None and birth_date is not None and passport_expires_on < birth_date:
        return "La fecha de vencimiento del pasaporte no puede ser anterior al nacimiento."
    must_cover = passport_must_cover(
        is_foreign=is_foreign, nationality=nationality, international=international
    )
    if must_cover and travel_on is not None and passport_expires_on is None and not international:
        return "Una persona extranjera necesita la fecha de vencimiento del pasaporte."
    if (
        must_cover
        and passport_expires_on is not None
        and travel_on is not None
        and passport_expires_on < travel_on
    ):
        who = (full_name or "").strip() or "esta persona"
        return (
            f"El pasaporte de {who} vence el {_shown(passport_expires_on)}, "
            f"antes del viaje del {_shown(travel_on)}."
        )
    if not person_document_key(cedula, passport):
        return "Cada persona necesita cédula o pasaporte."
    return None


def directory_issue(**kwargs: object) -> str | None:
    """Same person rules, without a flight: passport expiry is not required."""
    return manifest_issue(**kwargs, international=False)  # type: ignore[arg-type]


def prepare_client(
    *,
    kind: str,
    document_type: str,
    document_number: str,
    passport_number: str | None,
) -> tuple[str | None, dict[str, str | None]]:
    """Returns (error, cleaned). A legal client is a RIF and has no passport."""
    number = (document_number or "").strip()
    passport = (passport_number or "").strip() or None
    if kind == KIND_LEGAL:
        if document_type != DOC_RIF:
            return "Un cliente jurídico se identifica con RIF.", {}
        if passport:
            return "Un cliente jurídico no lleva pasaporte.", {}
        passport = None
    elif kind == KIND_NATURAL:
        if document_type not in (DOC_CEDULA, DOC_PASSPORT):
            return "Una persona natural se identifica con cédula o pasaporte.", {}
        if document_type == DOC_PASSPORT:
            passport = passport or number
    else:
        return "El tipo de cliente debe ser natural o jurídico.", {}
    if not number or not normalize_document(number):
        return "Indica el número de documento.", {}
    return None, {
        "kind": kind,
        "document_type": document_type,
        "document_number": number,
        "passport_number": passport,
    }
