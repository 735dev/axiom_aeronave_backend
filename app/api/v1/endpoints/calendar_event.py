from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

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


@router.get("/", response_model=list[CalendarEventRead], summary="Events in a window")
async def list_events(
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    service: CalendarService = Depends(get_calendar_service),
):
    await service.dispatch_due()
    return await service.between(start or _default_start(), end or _default_end())


@router.get("/people/", response_model=list[CalendarPerson], summary="People who can be assigned")
async def list_people(service: CalendarService = Depends(get_calendar_service)):
    return await service.people()


@router.post("/", response_model=CalendarEventRead, status_code=status.HTTP_201_CREATED)
async def create_event(
    data: CalendarEventBody, service: CalendarService = Depends(get_calendar_service)
):
    return await service.create(data.model_dump())


@router.patch("/{event_id}/", response_model=CalendarEventRead)
async def update_event(
    event_id: UUID,
    data: CalendarEventUpdate,
    service: CalendarService = Depends(get_calendar_service),
):
    return await service.update(event_id, data.model_dump(exclude_unset=True))


@router.delete("/{event_id}/", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(event_id: UUID, service: CalendarService = Depends(get_calendar_service)):
    await service.delete(event_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
