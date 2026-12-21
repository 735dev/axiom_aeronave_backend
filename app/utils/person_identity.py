"""Identity rules for a client and for a person on a manifest.

A Venezuelan is identified by cédula and can fly inside the country without a
passport. A foreigner needs a passport that covers the last day of the trip.
An international operation also needs that passport for every person, including
Venezuelans. The directory does not know the flight, so expiry stays optional there.
"""

from __future__ import annotations

import re
from datetime import date

from app.utils.passengers import normalize_document

# Venezuelan cédula number, with or without the V/E letter: six to nine digits.
_CEDULA_NUMBER = re.compile(r"^\d{6,9}$")
# Passport from any country: letters and digits, no national shape.
_PASSPORT_NUMBER = re.compile(r"^[A-Z0-9]{6,12}$")
_PASSPORT_GAP = re.compile(r"[\s\-]")

KIND_NATURAL = "natural"
KIND_LEGAL = "legal"
DOC_CEDULA = "cedula"
DOC_RIF = "rif"
DOC_PASSPORT = "passport"
DOC_BIRTH_RECORD = "birth_record"
DOC_NOTARIZED_PERMIT = "notarized_permit"
DOC_OTHER = "other"
DOCUMENT_KINDS = frozenset(
    {DOC_CEDULA, DOC_PASSPORT, DOC_BIRTH_RECORD, DOC_NOTARIZED_PERMIT, DOC_OTHER}
)
MAX_PERSON_DOCUMENTS = 12
CEDULA_FROM_AGE = 10
ADULT_FROM_AGE = 18
FLIGHT_FIT = "fit"
FLIGHT_UNFIT = "unfit"
FLIGHT_STATUSES = frozenset({FLIGHT_FIT, FLIGHT_UNFIT})
MANIFEST_ROLES = frozenset({"pilot", "copilot"})
UNFIT_MESSAGE = "Esta persona no está apta para volar."


def person_document_key(
    document: str | None,
    passport_number: str | None,
    birth_record: str | None = None,
) -> str:
    """Comparable identity: the cédula, otherwise the passport, otherwise the birth record."""
    return (
        normalize_document(document or "")
        or normalize_document(passport_number or "")
        or normalize_document(birth_record or "")
    )


def clean_flight_status(value: str | None) -> tuple[str | None, str]:
    """`(error, status)`. Empty means fit. Only fit or unfit are accepted."""
    status = (value or FLIGHT_FIT).strip().lower()
    if status not in FLIGHT_STATUSES:
        return "El estatus es apta o no apta para volar.", FLIGHT_FIT
    return None, status


def may_mark_manifest(role_code: str | None) -> bool:
    """Pilot and copilot are the only ones who mark who flew."""
    return (role_code or "").strip().lower() in MANIFEST_ROLES


def disability_note_for(has_disability: bool, note: str | None) -> str | None:
    """The description exists only while the disability box is checked."""
    if not has_disability:
        return None
    text = (note or "").strip()
    return text or None


def disability_issue(has_disability: bool, note: str | None) -> str | None:
    if has_disability and not (note or "").strip():
        return "Si marcas discapacidad, describe el tipo."
    return None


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


def completed_years(birth: date, day: date) -> int:
    """Whole years on `day`. The birthday itself already counts as the new age."""
    years = day.year - birth.year
    if (day.month, day.day) < (birth.month, birth.day):
        years -= 1
    return years


def is_minor_on(birth: date, day: date) -> bool:
    """A minor has not turned 18 yet. The 18th birthday is an adult day."""
    return completed_years(birth, day) < ADULT_FROM_AGE


def roster_counts(births: list[date | None], day: date) -> dict[str, int]:
    """Read-only headcount. A missing birth date counts as an adult. Total = adults + minors."""
    minors = sum(1 for birth in births if birth is not None and is_minor_on(birth, day))
    total = len(births)
    return {"total": total, "adults": total - minors, "minors": minors}


def document_of(documents: list[dict[str, str]], kind: str) -> str | None:
    for item in documents:
        if item.get("kind") == kind and item.get("number"):
            return item["number"]
    return None


def compose_documents(
    *,
    document: str | None = None,
    passport_number: str | None = None,
    birth_record: str | None = None,
    notarized_permit: str | None = None,
    documents: list | None = None,
) -> tuple[str | None, list[dict[str, str]]]:
    """One person keeps one or more documents. Scalars are merged into that list."""
    found: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(
        kind: str,
        number: str | None,
        label: str | None = None,
        file_name: str | None = None,
        attachment_id: str | None = None,
    ) -> str | None:
        value = (number or "").strip() or (file_name or "").strip()
        if not value:
            return None
        if kind not in DOCUMENT_KINDS:
            return "El tipo de documento no es válido."
        key = (kind, value.casefold())
        if key in seen:
            return None
        seen.add(key)
        item = {"kind": kind, "number": value}
        cleaned = (label or "").strip()
        if cleaned:
            item["label"] = cleaned[:80]
        stored = (file_name or "").strip()
        if stored:
            item["file_name"] = stored[:200]
        if attachment_id:
            item["attachment_id"] = attachment_id
        found.append(item)
        return None

    for raw in documents or []:
        if not isinstance(raw, dict):
            return "Cada documento adjunto necesita tipo y número.", []
        problem = add(
            str(raw.get("kind") or "").strip(),
            None if raw.get("number") is None else str(raw.get("number")),
            None if raw.get("label") is None else str(raw.get("label")),
            None if raw.get("file_name") is None else str(raw.get("file_name")),
            None if raw.get("attachment_id") is None else str(raw.get("attachment_id")),
        )
        if problem:
            return problem, []
    for kind, number in (
        (DOC_CEDULA, document),
        (DOC_PASSPORT, passport_number),
        (DOC_BIRTH_RECORD, birth_record),
        (DOC_NOTARIZED_PERMIT, notarized_permit),
    ):
        problem = add(kind, number)
        if problem:
            return problem, []
    if len(found) > MAX_PERSON_DOCUMENTS:
        return "Una persona puede tener hasta 12 documentos.", []
    return None, found


def keep_document_files(documents: list[dict], previous: list | None) -> list[dict]:
    """A later save of the cédula number must not drop the archived scan."""
    stored: dict[str, str] = {}
    other: dict[str, str] = {}
    for item in previous or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "")
        name = str(item.get("file_name") or "").strip()
        if not kind or not name:
            continue
        if kind == "other":
            other.setdefault(str(item.get("number") or "").casefold(), name[:200])
        else:
            stored.setdefault(kind, name[:200])
    for item in documents:
        if item.get("file_name"):
            continue
        kind = item.get("kind")
        if kind == "other":
            found = other.get(str(item.get("number") or "").casefold())
        else:
            found = stored.get(kind)
        if found:
            item["file_name"] = found
    return documents


def manifest_fingerprint(rows: list[dict]) -> tuple:
    """Identity of a manifest, ignoring who already flew. Order does not matter."""
    keys = (
        "document_key",
        "full_name",
        "document",
        "nationality",
        "birth_date",
        "is_foreign",
        "passport_number",
        "passport_expires_on",
        "birth_record",
        "notarized_permit",
        "travels_with_parents",
        "has_disability",
        "disability_note",
        "needs_wheelchair",
        "has_minor_permit",
        "alights_at",
        "boards_at",
        "leg",
        "person_id",
        "passport_ref",
    )
    snaps = []
    for row in rows:
        docs = tuple(
            sorted(
                (
                    item.get("kind"),
                    item.get("number"),
                    item.get("label"),
                )
                for item in (row.get("documents") or [])
                if isinstance(item, dict)
            )
        )
        snaps.append(tuple(row.get(key) for key in keys) + (docs,))
    return tuple(sorted(snaps, key=lambda item: (str(item[0]), str(item[1]))))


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
    birth_record: str | None = None,
    travels_with_parents: bool | None = None,
    notarized_permit: str | None = None,
) -> str | None:
    if not (full_name or "").strip():
        return "Cada persona necesita nombre."
    if not (nationality or "").strip():
        return "Cada persona necesita nacionalidad."
    if birth_date is None:
        return "Cada persona necesita fecha de nacimiento."
    cedula = (document or "").strip()
    passport = (passport_number or "").strip()
    record = (birth_record or "").strip()
    permit = (notarized_permit or "").strip()
    # Age rules use the trip day when there is one, otherwise today (the directory).
    years = completed_years(birth_date, travel_on or date.today())
    under_ten = years < CEDULA_FROM_AGE
    minor = years < ADULT_FROM_AGE
    if under_ten and not record:
        return "Un menor de 10 años se identifica con la partida de nacimiento, no con cédula."
    if not is_foreign and not cedula and not under_ten:
        if minor and _venezuelan(nationality):
            return "Desde los 10 años un venezolano necesita cédula."
        return "Una persona nacional necesita cédula."
    if minor and not under_ten and not is_foreign and _venezuelan(nationality) and not record:
        return "Un menor venezolano necesita la partida de nacimiento."
    if minor and travels_with_parents is False and not permit:
        return "Si el menor no viaja con sus padres, el permiso notariado es obligatorio."
    if is_foreign and not passport:
        return "Una persona extranjera necesita número de pasaporte."
    if international and not passport:
        return "En un vuelo internacional cada persona necesita número de pasaporte."
    if international and passport_expires_on is None:
        return (
            "En un vuelo internacional cada persona necesita la fecha de vencimiento del pasaporte."
        )
    if (
        passport_expires_on is not None
        and birth_date is not None
        and passport_expires_on < birth_date
    ):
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
    if not person_document_key(cedula, passport, record):
        return "Cada persona necesita cédula o pasaporte."
    shape = document_shape_issue(cedula, passport)
    if shape:
        return shape
    return None


def document_shape_issue(document: str | None, passport: str | None) -> str | None:
    """Format only. An empty value is someone else's problem (missing, not malformed)."""
    raw = (document or "").strip().upper()
    if raw and raw not in {"V", "E"}:
        body = raw[1:] if raw[:1] in "VE" else raw
        body = body.replace("-", "").replace(".", "").replace(" ", "")
        if not _CEDULA_NUMBER.fullmatch(body):
            return "La cédula es de 6 a 9 números."
    number = _PASSPORT_GAP.sub("", (passport or "").strip()).upper()
    if number and not _PASSPORT_NUMBER.fullmatch(number):
        return "El pasaporte es de 6 a 12 letras o números."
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
