from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from fastapi_restful.cbv import cbv

from app.api.base import ContractController
from app.config.pagination import DEFAULT_PAGE_SIZE, MAX_PAGE_NUMBER, MAX_PAGE_SIZE
from app.schemas.client import ClientBody, ClientRead, ClientUpdate
from app.schemas.common import Page
from app.services.client_service import ClientService
from app.services.dependency import get_client_service

router = APIRouter(prefix="/clients", tags=["Clients"])


@cbv(router)
class ClientController(ContractController):
    service: ClientService = Depends(get_client_service)
    schema_class = ClientRead

    @router.get("/", response_model=Page[ClientRead], summary="Clients")
    async def list_clients(
        self,
        q: str | None = Query(default=None, max_length=100),
        kind: str | None = Query(default=None, max_length=20),
        is_active: bool | None = Query(default=None),
        page: int = Query(default=1, ge=1, le=MAX_PAGE_NUMBER),
        limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ):
        return await super().list()

    @router.get("/{id}/", response_model=ClientRead, summary="Client")
    async def retrieve(self, id: UUID):
        return await super().retrieve(id)

    @router.post("/", response_model=ClientRead, status_code=status.HTTP_201_CREATED)
    async def create(self, data: ClientBody):
        return await super().create(data)

    @router.patch("/{id}/", response_model=ClientRead, summary="Update a client")
    async def update(self, id: UUID, data: ClientUpdate):
        return await super().update(id, data)
