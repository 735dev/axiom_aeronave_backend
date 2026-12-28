"""Passengers of an operation's manifest and the search across operations (§6.17)."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from fastapi_basekit.exceptions.api_exceptions import NotFoundException
from sqlalchemy.orm.attributes import flag_modified

from app.config.closing import MAX_PASSENGER_QUERY
from app.exceptions.closing import PassengerError
from app.exceptions.tickets import TicketError
from app.models.passenger import TicketPassenger
from app.models.ticket import Ticket
from app.repositories.catalog import CatalogItemRepository
from app.repositories.client import PersonRepository
from app.repositories.passenger import PassengerMatch, TicketPassengerRepository
from app.repositories.ticket_support import TicketSupportRepository
from app.services.base import ProjectService
from app.utils.capacity import seat_limit, seat_message
from app.utils.passenger_mode import (
    MODE_PEOPLE,
    age_group,
    clear_people_counts,
    flight_day,
    boarding_problem,
    condition_modes,
    landing_problem,
    leg_value,
    pickup_codes,
    write_people_counts,
)
from app.utils.passengers import clean_query, document_query, fold_text
from app.utils.person_identity import (
    FLIGHT_UNFIT,
    UNFIT_MESSAGE,
    compose_documents,
    disability_note_for,
    manifest_fingerprint,
    manifest_issue,
    may_mark_manifest,
    person_document_key,
    travel_day,
    document_of,
)
from app.utils.reservation import occupation, overlaps, passenger_busy_message
from app.utils.ticket_access import can_correct, can_edit, viewable_type_codes

NO_EDIT_MESSAGE = "No tienes permiso para editar este tipo de registro."
CREW_MANIFEST_MESSAGE = (
    "La tripulación marca quién viajó. Las personas las agrega o quita Gerencia General."
)


class PassengerService(ProjectService[Ticket]):
    repository: TicketPassengerRepository
    supports: TicketSupportRepository
    persons: PersonRepository
    catalogs: CatalogItemRepository

    async def _operation(self, id: UUID, lock: bool = False) -> Ticket:  # noqa: A002
        ticket = await (self.repository.get_locked(id) if lock else self.repository.get(id))
        if ticket is None or not ticket.type.is_root:
            raise NotFoundException("no encontrado")
        return ticket

    def _may_read_people(self) -> bool:
        return "passengers.view" in self.principal.permissions

    async def manifest(self, id: UUID) -> list[TicketPassenger]:  # noqa: A002
        ticket = await self._operation(id)
        if not self._may_read_people():
            raise TicketError(
                "forbidden", "No tienes permiso para ver el personal de esta operación."
            )
        return await self.repository.manifest(ticket.id)

    async def client_people(self, id: UUID):  # noqa: A002
        """People already saved for this operation's client.

        Whoever can read the manifest can pick them. The global directory stays behind
        `persons.view`, so a pilot does not browse every client.
        """
        ticket = await self._operation(id)
        if not self._may_read_people():
            raise TicketError(
                "forbidden", "No tienes permiso para ver el personal de esta operación."
            )
        if ticket.client_id is None:
            return []
        return await self.persons.of_client(ticket.client_id)

    async def replace(self, id: UUID, data: Any) -> list[TicketPassenger]:  # noqa: A002
        body = data.model_dump() if hasattr(data, "model_dump") else dict(data)
        ticket = await self._operation(id, lock=True)
        if not self._may_read_people():
            raise TicketError(
                "forbidden", "No tienes permiso para ver el personal de esta operación."
            )
        if self.principal.role_code == "admin":
            raise TicketError(
                "forbidden",
                "Administración puede consultar el manifiesto. Gerencia y la tripulación registran el vuelo.",
            )
        payload = ticket.payload or {}
        existing = await self.repository.manifest(ticket.id)
        management_preflight = self.principal.role_code == "executive" and can_correct(
            self.principal.permissions, ticket.type.code
        )
        if not can_edit(self.principal.permissions, ticket.type.code) and not management_preflight:
            raise TicketError("forbidden", NO_EDIT_MESSAGE)
        if ticket.status.is_final:
            await self.repository.record_denied(ticket, "actualizar el manifiesto de")
            raise TicketError("locked", f"{ticket.code} está cerrado y no admite cambios.")
        departed = any(
            isinstance(payload.get(key), str) and bool(payload[key].strip())
            for key in ("actual_departure", "actual_arrival")
        )
        departed = departed or any(
            decision.step_code == "requirements" and decision.decision == "done"
            for decision in ticket.decisions
        )
        crew = may_mark_manifest(self.principal.role_code)
        if not departed:
            reports = await self.repository.children_of(ticket.id, "technical_report")
            departed = any(
                any(
                    isinstance(report.payload.get(key), str) and report.payload[key].strip()
                    for key in ("actual_departure", "actual_arrival")
                )
                for report in reports
            )
        # After departure only the pilot and the copilot may mark who flew.
        # Everyone else is refused before any other change is considered.
        if departed and not crew:
            await self.repository.record_denied(ticket, "actualizar el manifiesto de")
            raise TicketError(
                "locked",
                "El vuelo ya salió. Las personas se agregan o se quitan antes de la salida.",
            )

        international = (ticket.payload or {}).get("scope") == "international"
        travel_on = travel_day(ticket.payload) or date.today()
        previous_traveled = {row.document_key: row.traveled for row in existing}
        aboard = {row.document_key for row in existing}
        prior_documents = {row.document_key: row.documents or [] for row in existing}
        aboard_ids = {row.person_id for row in existing if row.person_id}
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in body["passengers"]:
            name = " ".join(item["full_name"].split())
            document = (item.get("document") or "").strip()
            passport = (item.get("passport_number") or "") or None
            if isinstance(passport, str):
                passport = passport.strip() or None
            raw_documents = item.get("documents") or []
            dumped = [
                doc.model_dump() if hasattr(doc, "model_dump") else doc for doc in raw_documents
            ]
            doc_problem, documents = compose_documents(
                document=document,
                passport_number=passport,
                birth_record=item.get("birth_record"),
                notarized_permit=item.get("notarized_permit"),
                documents=dumped,
            )
            if doc_problem:
                raise PassengerError("validation", doc_problem, "passengers")
            document = document or (document_of(documents, "cedula") or "")
            passport = passport or document_of(documents, "passport")
            birth_record = (item.get("birth_record") or "").strip() or document_of(
                documents, "birth_record"
            )
            notarized = (item.get("notarized_permit") or "").strip() or document_of(
                documents, "notarized_permit"
            )
            problem = manifest_issue(
                full_name=name,
                nationality=item.get("nationality"),
                birth_date=item.get("birth_date"),
                is_foreign=bool(item.get("is_foreign")),
                document=document,
                passport_number=passport,
                passport_expires_on=item.get("passport_expires_on"),
                international=international,
                travel_on=travel_on,
                birth_record=birth_record,
                travels_with_parents=item.get("travels_with_parents"),
                notarized_permit=notarized,
            )
            if problem:
                raise PassengerError("validation", problem, "passengers")
            key = person_document_key(document, passport, birth_record)
            previous_documents = {
                (doc.get("kind"), doc.get("number")): doc.get("attachment_id")
                for doc in prior_documents.get(key, [])
                if doc.get("attachment_id")
            }
            for doc in documents:
                attachment_id = doc.get("attachment_id") or previous_documents.get(
                    (doc["kind"], doc["number"])
                )
                if attachment_id:
                    if not await self.supports.belongs_to(ticket.id, UUID(attachment_id)):
                        raise PassengerError(
                            "validation",
                            "El documento debe pertenecer a esta operación.",
                            "passengers",
                        )
                    doc["attachment_id"] = attachment_id
            label = document or passport or birth_record or ""
            if key in seen:
                raise PassengerError(
                    "validation",
                    f"El documento {label} está repetido en el manifiesto.",
                    "passengers",
                )
            seen.add(key)
            reference = item.get("passport_file_id")
            if reference is not None and not await self.supports.belongs_to(ticket.id, reference):
                # Never trust a reference from the client: it must be a support of THIS
                # operation, or a manifest could point at another expedient's file.
                raise PassengerError(
                    "validation",
                    "El pasaporte debe ser un soporte de esta operación.",
                    "passengers",
                )
            person_id = await self._linked_person(
                ticket,
                item,
                name,
                document,
                passport,
                key,
                birth_record=birth_record,
                notarized=notarized,
                documents=documents,
                already=key in aboard or item.get("person_id") in aboard_ids,
            )
            born = item.get("birth_date")
            modes = condition_modes(ticket.payload)
            leg = leg_value(item.get("leg"), round_trip="round_trip" in modes)
            where = (item.get("alights_at") or "").strip().upper() or None
            boards = (item.get("boards_at") or "").strip().upper() or None
            if leg == "back":
                where = None
                boards = None
            elif "stopover" not in modes or len(pickup_codes(ticket.payload)) < 2:
                boards = None
            off = landing_problem(ticket.payload, where)
            if off:
                raise PassengerError("validation", off, "passengers")
            boarded = boarding_problem(ticket.payload, boards)
            if boarded:
                raise PassengerError("validation", boarded, "passengers")
            rows.append(
                {
                    "full_name": name,
                    "document": document,
                    "nationality": str(item.get("nationality") or "").strip() or None,
                    "birth_date": born,
                    "is_foreign": bool(item.get("is_foreign")),
                    "passport_number": passport,
                    "passport_expires_on": item.get("passport_expires_on"),
                    "person_id": person_id,
                    "passport_ref": reference,
                    "is_minor": age_group(born, flight_day(ticket.payload)) == "minor",
                    "has_disability": bool(item.get("has_disability")),
                    "needs_wheelchair": bool(item.get("needs_wheelchair")),
                    "has_minor_permit": bool(item.get("has_minor_permit")),
                    "birth_record": birth_record,
                    "documents": documents,
                    "travels_with_parents": item.get("travels_with_parents"),
                    "notarized_permit": notarized,
                    "disability_note": disability_note_for(
                        bool(item.get("has_disability")), item.get("disability_note")
                    ),
                    "traveled": (
                        item["traveled"]
                        if crew and item.get("traveled") is not None
                        else previous_traveled.get(key)
                    ),
                    "alights_at": where,
                    "boards_at": boards,
                    "leg": leg,
                    "name_key": fold_text(name),
                    "document_key": key,
                }
            )
        if (
            management_preflight
            and existing
            and payload.get("regime") != "rav_91"
            and seen != aboard
        ):
            raise TicketError(
                "forbidden", "Gerencia puede añadir pasajeros después del requerimiento en RAV 91."
            )
        if departed and not self._same_manifest(existing, rows):
            await self.repository.record_denied(ticket, "actualizar el manifiesto de")
            raise TicketError(
                "locked",
                "El vuelo ya salió. Las personas se agregan o se quitan antes de la salida.",
            )
        crew_marks_only = crew and not can_correct(self.principal.permissions, ticket.type.code)
        if crew_marks_only and not self._same_manifest(existing, rows):
            await self.repository.record_denied(ticket, "actualizar el manifiesto de")
            raise TicketError("forbidden", CREW_MANIFEST_MESSAGE)
        payload = dict(ticket.payload or {})
        payload["passenger_mode"] = MODE_PEOPLE
        if rows:
            write_people_counts(payload, [row["birth_date"] for row in rows], flight_day(payload))
        else:
            clear_people_counts(payload)
        ticket.payload = payload
        flag_modified(ticket, "payload")
        await self._guard_manifest_seats(ticket, len(rows))
        await self._reject_same_hour(ticket, rows)
        return await self.repository.replace_manifest(ticket, rows)

    def _same_manifest(self, saved: list[TicketPassenger], rows: list[dict[str, Any]]) -> bool:
        """True when only the traveled mark changed. Documents are compared after merge."""

        def shaped(row: dict[str, Any]) -> dict[str, Any]:
            _, documents = compose_documents(
                document=row.get("document"),
                passport_number=row.get("passport_number"),
                birth_record=row.get("birth_record"),
                notarized_permit=row.get("notarized_permit"),
                documents=row.get("documents"),
            )
            copy = dict(row)
            copy["documents"] = documents
            return copy

        previous = [
            shaped(
                {
                    "document_key": person.document_key,
                    "full_name": person.full_name,
                    "document": person.document,
                    "nationality": person.nationality,
                    "birth_date": person.birth_date,
                    "is_foreign": person.is_foreign,
                    "passport_number": person.passport_number,
                    "passport_expires_on": person.passport_expires_on,
                    "birth_record": person.birth_record,
                    "notarized_permit": person.notarized_permit,
                    "travels_with_parents": person.travels_with_parents,
                    "has_disability": person.has_disability,
                    "disability_note": person.disability_note,
                    "needs_wheelchair": person.needs_wheelchair,
                    "has_minor_permit": person.has_minor_permit,
                    "alights_at": person.alights_at,
                    "boards_at": person.boards_at,
                    "leg": person.leg,
                    "person_id": person.person_id,
                    "passport_ref": person.passport_ref,
                    "documents": list(person.documents or []),
                }
            )
            for person in saved
        ]
        return manifest_fingerprint(previous) == manifest_fingerprint([shaped(row) for row in rows])

    async def _reject_same_hour(self, ticket: Ticket, rows: list[dict[str, Any]]) -> None:
        window = occupation(ticket.payload or {})
        if window is None:
            return
        seated = [
            (row["full_name"], row["document_key"]) for row in rows if row.get("document_key")
        ]
        if not seated:
            return
        trips = await self.repository.open_trips([key for _, key in seated], ticket.id)
        by_key: dict[str, list[tuple[Any, Ticket]]] = {}
        for passenger, other in trips:
            by_key.setdefault(passenger.document_key, []).append((passenger, other))
        for name, key in seated:
            for _passenger, other in by_key.get(key, []):
                there = occupation(other.payload or {})
                if there is None or not overlaps(window, there):
                    continue
                aircraft = other.aircraft_code or str((other.payload or {}).get("aircraft") or "")
                raise PassengerError(
                    "validation",
                    passenger_busy_message(name, aircraft, other.code, other.payload or {}),
                    "passengers",
                )

    async def _guard_manifest_seats(self, ticket: Ticket, count: int) -> None:
        aircraft = (ticket.payload or {}).get("aircraft")
        if not isinstance(aircraft, str) or not aircraft.strip() or count == 0:
            return
        tail = aircraft.strip().upper()
        sheets = await self.catalogs.active_extras("aircraft_sheets")
        limit = seat_limit(sheets.get(tail))
        if limit is None or count <= limit:
            return
        raise PassengerError(
            "validation", seat_message(tail, count, limit, manifest=True), "passengers"
        )

    async def _linked_person(
        self,
        ticket: Ticket,
        item: dict[str, Any],
        name: str,
        document: str,
        passport: str | None,
        key: str,
        *,
        birth_record: str | None,
        notarized: str | None,
        documents: list[dict[str, str]],
        already: bool,
    ):
        """A person stays in the directory only when the operation has a client.

        Without a client the row lives on the manifest alone. With a client, picking an
        existing person or typing a new one writes the same directory.
        """
        wanted = item.get("person_id")
        if ticket.client_id is None:
            if wanted is not None:
                raise PassengerError(
                    "validation",
                    "Esta operación no tiene cliente: la persona queda solo en el manifiesto.",
                    "passengers",
                )
            return None
        has_disability = bool(item.get("has_disability"))
        values = {
            "full_name": name,
            "nationality": str(item.get("nationality") or "").strip(),
            "birth_date": item.get("birth_date"),
            "is_foreign": bool(item.get("is_foreign")),
            "document": document,
            "passport_number": passport,
            "passport_expires_on": item.get("passport_expires_on"),
            "birth_record": birth_record,
            "documents": [
                {key: value for key, value in doc.items() if key != "attachment_id"}
                for doc in documents
            ],
            "travels_with_parents": item.get("travels_with_parents"),
            "notarized_permit": notarized,
            "has_disability": has_disability,
            "disability_note": disability_note_for(has_disability, item.get("disability_note")),
            "name_key": fold_text(name),
            "document_key": key,
            "is_active": True,
        }

        def reject_if_unfit(person: Any) -> None:
            # Already on this manifest: the crew can still mark who flew.
            if person.flight_status == FLIGHT_UNFIT and not already:
                raise PassengerError("validation", UNFIT_MESSAGE, "passengers")

        if wanted is not None:
            person = await self.persons.get(wanted)
            if person is None or person.client_id != ticket.client_id:
                raise PassengerError(
                    "validation",
                    "La persona no pertenece al cliente de esta operación.",
                    "passengers",
                )
            reject_if_unfit(person)
            other = await self.persons.by_document_key(ticket.client_id, key)
            if other is not None and other.id != person.id:
                raise PassengerError(
                    "validation",
                    "Ese cliente ya tiene otra persona con ese documento.",
                    "passengers",
                )
            saved = await self.persons.apply(person, values)
            return saved.id
        found = await self.persons.by_document_key(ticket.client_id, key)
        if found is not None:
            reject_if_unfit(found)
            saved = await self.persons.apply(found, values)
            return saved.id
        created = await self.persons.create(
            {**values, "client_id": ticket.client_id, "flight_status": "fit"}
        )
        return created.id

    async def search(self, query: str) -> list[PassengerMatch]:
        """Scope first: with no readable operation type the answer is 404, the same one a
        missing resource gives (a 403 would confirm there is data to protect)."""
        await self.throttle("search")
        held = self.principal.permissions
        viewable = viewable_type_codes(held)
        if viewable is not None and not viewable & await self.repository.root_type_codes():
            raise NotFoundException("no encontrado")
        text = clean_query(query[:MAX_PASSENGER_QUERY])
        name_key = fold_text(text)
        if not name_key:
            # No text: the most recent people. Who may see this is the permission's job.
            return await self.repository.search(None, None)
        return await self.repository.search(name_key, document_query(text))
