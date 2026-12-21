"""Expire the operations whose day passed while still «Programada».

`python -m app.scripts.expire_operations`. The API also runs it on a timer
(OPERATION_EXPIRY_INTERVAL_SECONDS); cron is the fallback. Idempotent and safe
with several replicas: a row another sweep holds is skipped.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date

from app.config import database
from app.repositories.operation_expiry import OperationExpiryRepository
from app.utils.operation_rules import caracas_today

logger = logging.getLogger(__name__)

# ---------------------------------------------
#                    Barrido
# ---------------------------------------------


async def sweep_once(today: date | None = None) -> list[str]:
    async with database.AsyncSessionFactory() as session:
        codes = await OperationExpiryRepository(session).expire_before(today or caracas_today())
        await session.commit()
    if codes:
        logger.info("operations expired: %s", ", ".join(codes))
    return codes


async def sweep_forever(interval: int) -> None:
    """A failed sweep is logged and retried on the next tick; it never stops the API."""
    while True:
        try:
            await sweep_once()
        except Exception:
            logger.exception("operation expiry sweep failed")
        await asyncio.sleep(interval)


# ---------------------------------------------
#                Punto de entrada
# ---------------------------------------------


async def main() -> list[str]:
    codes = await sweep_once()
    await database.close_db()
    return codes


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    expired = asyncio.run(main())
    print(f"operations expired: {', '.join(expired) or 'none'}")
