"""One pass for the operation data that a database created earlier does not receive.

`python -m app.scripts.apply_operation_data`

The seed leaves an existing ticket type alone, so Planificación stays an empty
"Cumplido" dialog until this runs. This script does both jobs:

- refresh the operation catalogs from the seed (fleet, sheets, the airports
  listed there, the FBO and the fuel brokers);
- add the flowchart marks on the operation and on the technical report.

It does not retire tails and it does not activate an airport that is not in the seed.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.scripts.apply_flowchart import run_upgrade as apply_flowchart
from app.scripts.init import SeedReport, _seed_catalogs
from app.utils.audit_context import without_audit
from app.utils.seed_loader import load_seeds

logger = logging.getLogger(__name__)


async def run(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _seed_catalogs(session, load_seeds(), report)
    flowchart = await apply_flowchart(session)
    for kind, count in flowchart.created.items():
        report.add(kind, count)
    return report


async def main() -> SeedReport:
    async with database.AsyncSessionFactory() as session:
        report = await run(session)
        await session.commit()
    await database.close_db()
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = asyncio.run(main())
    print(f"operation data: {result.created or 'already applied'}")
