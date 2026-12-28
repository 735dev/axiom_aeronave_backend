"""Compare the ticket configuration of this database with the seed: `python -m app.scripts.check_config`.

It only reads. Exits with 1 when a type, field, option, step, status or role is missing, which
means an `apply_*` script was not run. Differences in permissions are listed and do not fail:
an administrator may have set them.
"""

from __future__ import annotations

import asyncio
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.models.access import Role
from app.models.ticket import TicketType
from app.utils.config_drift import Drift, TypeState, config_drift
from app.utils.seed_loader import load_seeds


async def read_drift(session: AsyncSession) -> Drift:
    types = (await session.execute(select(TicketType))).scalars().unique().all()
    roles = (await session.execute(select(Role))).scalars().unique().all()
    return config_drift(
        load_seeds(),
        {
            item.code: TypeState(
                fields={f.key: {str(o["value"]) for o in f.options or []} for f in item.fields},
                steps={step.code for step in item.steps},
                statuses={status.code for status in item.statuses},
            )
            for item in types
        },
        {role.code: set(role.permission_codes) for role in roles},
    )


async def main() -> int:
    async with database.AsyncSessionFactory() as session:
        drift = await read_drift(session)
    await database.close_db()
    for line in drift.missing:
        print(f"FALTA {line}")
    for line in drift.grants:
        print(f"permiso: {line}")
    if drift.missing:
        print("Configuración incompleta: falta correr el script apply_* que corresponda.")
        return 1
    print("Configuración completa.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
