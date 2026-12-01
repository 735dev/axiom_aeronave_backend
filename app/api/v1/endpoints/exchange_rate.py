from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi_restful.cbv import cbv

from app.config.settings import get_settings
from app.integrations.exchange_rate import ExchangeRateUnavailable, get_exchange_rate
from app.schemas.exchange_rate import DailyRateSyncRead, ExchangeRateRead
from app.services.catalog_service import CatalogService
from app.services.dependency import get_catalog_service

router = APIRouter(prefix="/exchange-rate", tags=["Exchange rate"])


@cbv(router)
class ExchangeRateController:
    catalog: CatalogService = Depends(get_catalog_service)

    @router.post(
        "/sync/",
        response_model=DailyRateSyncRead,
        summary="Look up the official dollar and euro quotes and store them for today",
    )
    async def sync_today(self):
        settings = get_settings()
        try:
            usd = await get_exchange_rate(settings, "USD")
            eur = await get_exchange_rate(settings, "EUR")
        except ExchangeRateUnavailable:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"message": "No se pudo consultar la tasa. Escríbela a mano."},
            ) from None
        day = datetime.now(ZoneInfo(settings.BUSINESS_TIMEZONE)).date()
        item, created = await self.catalog.save_daily_quotes(day=day, usd=usd.rate, eur=eur.rate)
        return DailyRateSyncRead(
            id=item.id, code=item.code, name=item.name, extra=item.extra, created=created
        )

    @router.get("/", response_model=ExchangeRateRead, summary="Official Bs/USD rate of the day")
    async def current(self):
        try:
            found = await get_exchange_rate(get_settings())
        except ExchangeRateUnavailable:
            # Generic to the client: the detail went to the log. The form asks for it by hand.
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"message": "No se pudo consultar la tasa. Escríbela a mano."},
            )
        return ExchangeRateRead(
            rate=found.rate,
            source=found.source,
            effective_date=found.effective_date,
            fetched_at=found.fetched_at,
        )
