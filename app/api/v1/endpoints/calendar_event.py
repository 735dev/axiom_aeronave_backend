from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi_restful.cbv import cbv

from app.schemas.calendar_event import (
    CalendarEventBody,
    CalendarEventRead,
    CalendarEventUpdate,
    CalendarPerson,
)
from app.services.calendar_service import CalendarService
from app.services.dependency import get_calendar_service

router = APIRouter(prefix="/calendar", tags=["Calendar"])


def _default_start() -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=7)


def _default_end() -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=60)


@cbv(router)
class CalendarEventController:
    service: CalendarService = Depends(get_calendar_service)

    @router.get("/", response_model=list[CalendarEventRead], summary="Events in a window")
    async def list_events(
        self,
        start: datetime | None = Query(default=None),
        end: datetime | None = Query(default=None),
    ):
        await self.service.dispatch_due()
        return await self.service.between(start or _default_start(), end or _default_end())

    @router.get(
        "/people/", response_model=list[CalendarPerson], summary="People who can be assigned"
    )
    async def list_people(self):
        return await self.service.people()

    @router.post("/", response_model=CalendarEventRead, status_code=status.HTTP_201_CREATED)
    async def create_event(self, data: CalendarEventBody):
        return await self.service.create(data.model_dump())

    @router.patch("/{event_id}/", response_model=CalendarEventRead)
    async def update_event(
        self,
        event_id: UUID,
        data: CalendarEventUpdate,
    ):
        return await self.service.update(event_id, data.model_dump(exclude_unset=True))

    @router.delete("/{event_id}/", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_event(self, event_id: UUID):
        await self.service.delete(event_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
