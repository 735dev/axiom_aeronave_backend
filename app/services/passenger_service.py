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
from app.utils.headcount import manifest_size_issue
from app.utils.passenger_mode import (
    MODE_COUNTS,
    MODE_PEOPLE,
    age_group,
    flight_day,
    landing_problem,
    write_people_counts,
)
from app.utils.passengers import clean_query, document_query, fold_text
from app.utils.person_identity import manifest_issue, person_document_key, travel_day
from app.utils.reservation import occupation, overlaps, passenger_busy_message
from app.utils.ticket_access import can_edit, viewable_type_codes

NO_EDIT_MESSAGE = "No tienes permiso para editar este tipo de registro."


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
        # Nombre y cédula del manifiesto: operaciones, pilotos y administración.
        # Gerencia General ve la cantidad, no la identidad. El superusuario tiene el permiso.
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
        if not can_edit(self.principal.permissions, ticket.type.code):
            raise TicketError("forbidden", NO_EDIT_MESSAGE)
        if ticket.status.is_final:
            await self.repository.record_denied(ticket, "actualizar el manifiesto de")
            raise TicketError("locked", f"{ticket.code} está cerrado y no admite cambios.")

        international = (ticket.payload or {}).get("scope") == "international"
        travel_on = travel_day(ticket.payload) or date.today()
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in body["passengers"]:
            name = " ".join(item["full_name"].split())
            document = (item.get("document") or "").strip()
            passport = (item.get("passport_number") or "") or None
            if isinstance(passport, str):
                passport = passport.strip() or None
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
            )
            if problem:
                raise PassengerError("validation", problem, "passengers")
            key = person_document_key(document, passport)
            label = document or passport or ""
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
            person_id = await self._linked_person(ticket, item, name, document, passport, key)
            born = item.get("birth_date")
            where = (item.get("alights_at") or "").strip().upper() or None
            off = landing_problem(ticket.payload, where)
            if off:
                raise PassengerError("validation", off, "passengers")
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
                    "alights_at": where,
                    "name_key": fold_text(name),
                    "document_key": key,
                }
            )
        mode = (ticket.payload or {}).get("passenger_mode")
        if mode == MODE_COUNTS:
            raise PassengerError(
                "validation",
                "Esta operación indica las personas por cantidades, no por lista.",
                "passengers",
            )
        if mode == MODE_PEOPLE:
            payload = dict(ticket.payload or {})
            write_people_counts(payload, [row["birth_date"] for row in rows], flight_day(payload))
            ticket.payload = payload
            flag_modified(ticket, "payload")
        mismatch = manifest_size_issue(ticket.payload, len(rows))
        if mismatch:
            raise PassengerError("validation", mismatch, "passengers")
        await self._guard_manifest_seats(ticket, len(rows))
        await self._reject_same_hour(ticket, rows)
        return await self.repository.replace_manifest(ticket, rows)

    async def _reject_same_hour(self, ticket: Ticket, rows: list[dict[str, Any]]) -> None:
        window = occupation(ticket.payload or {})
        if window is None:
            return
        seated = [(row["full_name"], row["document_key"]) for row in rows if row.get("document_key")]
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
        values = {
            "full_name": name,
            "nationality": str(item.get("nationality") or "").strip(),
            "birth_date": item.get("birth_date"),
            "is_foreign": bool(item.get("is_foreign")),
            "document": document,
            "passport_number": passport,
            "passport_expires_on": item.get("passport_expires_on"),
            "name_key": fold_text(name),
            "document_key": key,
            "is_active": True,
        }
        if wanted is not None:
            person = await self.persons.get(wanted)
            if person is None or person.client_id != ticket.client_id:
                raise PassengerError(
                    "validation",
                    "La persona no pertenece al cliente de esta operación.",
                    "passengers",
                )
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
            saved = await self.persons.apply(found, values)
            return saved.id
        created = await self.persons.create({**values, "client_id": ticket.client_id})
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
