"""One pass for the operation data that a database created earlier does not receive.

`python -m app.scripts.apply_operation_data`

The seed leaves an existing ticket type alone, so Planificación stays an empty
"Cumplido" dialog until this runs. This script does both jobs:

- refresh the operation catalogs from the seed (fleet, sheets, the airports
  listed there, the FBO and the fuel brokers);
- add the flowchart marks on the operation and on the technical report;
- add the DOSA and international expense concepts when they are missing.

It does not retire tails and it does not activate an airport that is not in the seed.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.repositories.catalog import CatalogItemRepository
from app.scripts.apply_flowchart import run_upgrade as apply_flowchart
from app.scripts.init import SeedReport, _seed_catalogs
from app.utils.audit_context import without_audit
from app.utils.seed_loader import load_seeds

logger = logging.getLogger(__name__)

# These concepts are the expense someone must upload after Planificación marks the item.
# They are inserted when missing. An administrator's rename of an existing code stays.
PLANNED_CONCEPTS = (
    {"code": "dosa", "name": "DOSA", "sort_order": 10},
    {"code": "international", "name": "Gasto internacional", "sort_order": 11},
)


async def _planned_concepts(session: AsyncSession, report: SeedReport) -> None:
    catalogs = CatalogItemRepository(session)
    for item in PLANNED_CONCEPTS:
        if await catalogs.get_by_catalog_code("expense_concepts", item["code"]):
            continue
        await catalogs.create(
            {
                "catalog": "expense_concepts",
                "code": item["code"],
                "name": item["name"],
                "extra": None,
                "is_system": False,
                "is_active": True,
                "sort_order": item["sort_order"],
            }
        )
        report.add("expense_concepts")


async def run(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _seed_catalogs(session, load_seeds(), report)
        await _planned_concepts(session, report)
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
