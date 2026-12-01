from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from fastapi_restful.cbv import cbv
from pydantic import BaseModel

from app.api.base import ContractController
from app.config.pagination import DEFAULT_PAGE_SIZE, MAX_PAGE_NUMBER, MAX_PAGE_SIZE
from app.models.client import Person
from app.schemas.client import PersonBody, PersonRead, PersonUpdate
from app.schemas.common import Page
from app.services.dependency import get_person_service
from app.services.person_service import PersonService

router = APIRouter(prefix="/persons", tags=["Persons"])


class PersonView(BaseModel):
    """Response shape. `client_name` comes from the loaded client."""

    @classmethod
    def from_person(cls, person: Person) -> PersonRead:
        return PersonRead(
            id=person.id,
            client_id=person.client_id,
            client_name=person.client.full_name if person.client else "",
            full_name=person.full_name,
            nationality=person.nationality,
            birth_date=person.birth_date,
            is_foreign=person.is_foreign,
            document=person.document,
            passport_number=person.passport_number,
            passport_expires_on=person.passport_expires_on,
            is_active=person.is_active,
            created_at=person.created_at,
        )


@cbv(router)
class PersonController(ContractController):
    service: PersonService = Depends(get_person_service)
    schema_class = PersonRead

    def format_response(self, data, pagination=None, message=None, response_status="success"):
        if pagination is not None:
            data = [PersonView.from_person(item) for item in data]
        elif data is not None and not isinstance(data, PersonRead):
            data = PersonView.from_person(data)
        return super().format_response(data, pagination, message, response_status)

    @router.get("/", response_model=Page[PersonRead], summary="People of the clients")
    async def list_people(
        self,
        q: str | None = Query(default=None, max_length=100),
        client_id: UUID | None = Query(default=None),
        is_active: bool | None = Query(default=None),
        page: int = Query(default=1, ge=1, le=MAX_PAGE_NUMBER),
        limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ):
        return await super().list()

    @router.get("/{id}/", response_model=PersonRead, summary="Person")
    async def retrieve(self, id: UUID):
        return await super().retrieve(id)

    @router.post("/", response_model=PersonRead, status_code=status.HTTP_201_CREATED)
    async def create(self, data: PersonBody):
        return await super().create(data)

    @router.patch("/{id}/", response_model=PersonRead, summary="Update a person")
    async def update(self, id: UUID, data: PersonUpdate):
        return await super().update(id, data)
