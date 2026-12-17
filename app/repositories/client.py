"""Clients and the people directory that hangs from them."""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from sqlalchemy import Integer, cast, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.config.audit import AuditEntity
from app.models.client import Client, Person
from app.models.ticket import TicketCounter
from app.repositories.base import AuditedRepository

CLIENT_SERIES = "client"
CLIENT_CODE_PAD = 4


class ClientRepository(AuditedRepository[Client]):
    model = Client
    audit_entity = AuditEntity.CLIENT
    audit_labels = {
        "code": "Código",
        "kind": "Tipo",
        "full_name": "Nombre",
        "document_type": "Tipo de documento",
        "document_number": "Documento",
        "passport_number": "Pasaporte",
        "is_active": "Activo",
    }
    default_ordering = ("full_name",)

    async def by_document_key(self, document_key: str) -> Client | None:
        query = select(Client).where(Client.document_key == document_key)
        return (await self.session.execute(query)).scalars().first()

    async def by_code(self, code: str) -> Client | None:
        query = select(Client).where(Client.code == code)
        return (await self.session.execute(query)).scalars().first()

    async def cover_series(self, code: str) -> None:
        """A handwritten CL- number must not be issued again by the counter."""
        match = re.fullmatch(r"CL-(\d+)", code)
        if match is None:
            return
        number = int(match.group(1))
        covered = (
            update(TicketCounter)
            .where(TicketCounter.series == CLIENT_SERIES)
            .values(last_value=func.greatest(TicketCounter.last_value, number))
        )
        if (await self.session.execute(covered)).rowcount:
            return
        insert = pg_insert(TicketCounter).values(series=CLIENT_SERIES, last_value=number)
        insert = insert.on_conflict_do_update(
            index_elements=[TicketCounter.series],
            set_={"last_value": func.greatest(TicketCounter.last_value, number)},
        )
        await self.session.execute(insert)

    async def next_code(self) -> str:
        """Next `CL-0001`. The counter only moves forward, including after a client is deactivated."""
        bump = (
            update(TicketCounter)
            .where(TicketCounter.series == CLIENT_SERIES)
            .values(last_value=TicketCounter.last_value + 1)
            .returning(TicketCounter.last_value)
        )
        row = (await self.session.execute(bump)).first()
        if row is None:
            number = cast(func.split_part(Client.code, "-", 2), Integer)
            floor = int(
                (
                    await self.session.execute(
                        select(func.max(number)).where(Client.code.op("~")(r"^CL-[0-9]+$"))
                    )
                ).scalar()
                or 0
            )
            insert = pg_insert(TicketCounter).values(series=CLIENT_SERIES, last_value=floor + 1)
            insert = insert.on_conflict_do_update(
                index_elements=[TicketCounter.series],
                set_={"last_value": TicketCounter.last_value + 1},
            ).returning(TicketCounter.last_value)
            value = int((await self.session.execute(insert)).scalar_one())
        else:
            value = int(row[0])
        return f"CL-{value:0{CLIENT_CODE_PAD}d}"


class PersonRepository(AuditedRepository[Person]):
    model = Person
    audit_entity = AuditEntity.PERSON
    audit_labels = {
        "full_name": "Nombre",
        "nationality": "Nacionalidad",
        "birth_date": "Fecha de nacimiento",
        "is_foreign": "Extranjero",
        "document": "Cédula",
        "passport_number": "Pasaporte",
        "passport_expires_on": "Vencimiento del pasaporte",
        "birth_record": "Partida de nacimiento",
        "documents": "Documentos",
        "travels_with_parents": "Viaja con sus padres",
        "notarized_permit": "Permiso notariado",
        "has_disability": "Discapacidad",
        "disability_note": "Tipo de discapacidad",
        "flight_status": "Apta para volar",
        "is_active": "Activo",
    }
    default_ordering = ("full_name",)

    async def by_document_key(self, client_id: UUID, document_key: str) -> Person | None:
        query = select(Person).where(
            Person.client_id == client_id, Person.document_key == document_key
        )
        return (await self.session.execute(query)).scalars().first()

    async def of_client(self, client_id: UUID) -> list[Person]:
        """Active people of one client, the list the manifest offers to pick from."""
        query = (
            select(Person)
            .where(Person.client_id == client_id, Person.is_active.is_(True))
            .order_by(Person.full_name)
        )
        return list((await self.session.execute(query)).scalars().all())

    async def apply(self, person: Person, values: dict[str, Any]) -> Person:
        for key, value in values.items():
            setattr(person, key, value)
        return await self.save(person)
