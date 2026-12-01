from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ExchangeRateRead(BaseModel):
    """Official Bs/USD rate proposed by the system. The person can always overwrite it."""

    rate: float
    source: str
    effective_date: str | None
    fetched_at: datetime


class DailyRateSyncRead(BaseModel):
    """The day's stored pair after a lookup. `created` is false when that date was replaced."""

    id: UUID
    code: str
    name: str
    extra: str | None = None
    created: bool

    model_config = ConfigDict(from_attributes=True)
