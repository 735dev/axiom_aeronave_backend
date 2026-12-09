"""Occupied tails and passengers for the flight calendar."""

from pydantic import BaseModel, Field


class BusyWindowRead(BaseModel):
    kind: str
    code: str
    aircraft: str
    name: str | None = None
    document: str | None = None
    start: str
    end: str


class AvailabilityRead(BaseModel):
    windows: list[BusyWindowRead] = Field(default_factory=list)
