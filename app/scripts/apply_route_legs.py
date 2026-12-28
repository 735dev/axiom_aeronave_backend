"""Return leg and the overnight stay, on a database that already exists.

`python -m app.scripts.apply_route_legs`. Safe to repeat.

The return names its own departure airport. Empty means the outbound destination.
The date and time are chosen again, and the arrival is another airport.
An overnight stay records the date the aircraft remains at the destination.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.models.ticket import TicketTypeField
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.init import SeedReport
from app.utils.audit_context import without_audit

logger = logging.getLogger(__name__)

FIELDS: tuple[dict[str, Any], ...] = (
    {
        "key": "return_origin",
        "label": "Sale de",
        "type": "select",
        "catalog": "airports",
        "help": "Aeropuerto del que sale la vuelta. Puede ser otro, distinto del destino de la ida.",
        "sort_order": 19,
    },
    {
        "key": "return_destination",
        "label": "Destino de la vuelta",
        "type": "select",
        "catalog": "airports",
        "help": "Solo con ida y vuelta. Es otro aeropuerto, distinto de donde sale la vuelta.",
        "sort_order": 20,
    },
    {
        "key": "return_arrival_date",
        "label": "Fecha aproximada de llegada",
        "type": "date",
        "catalog": None,
        "help": "Día aproximado en que llegan al aeropuerto de la vuelta, después de salir.",
        "sort_order": 21,
    },
    {
        "key": "return_arrival_time",
        "label": "Hora aproximada de llegada",
        "type": "time",
        "catalog": None,
        "help": "Hora aproximada en que llegan al aeropuerto de la vuelta.",
        "sort_order": 21,
    },
    {
        "key": "overnight_date",
        "label": "Fecha en el sitio",
        "type": "date",
        "catalog": None,
        "help": "Solo con pernocta. El día en que la aeronave queda en el destino, después de llegar.",
        "sort_order": 20,
    },
)

CONDITION_HELP = (
    "Ida y vuelta, solo dejar y solo buscar no van juntos. Ida y vuelta es el mismo cliente. "
    "La vuelta elige de qué aeropuerto sale, con otra fecha y hora, hacia otro aeropuerto. "
    "Pernocta pide desde cuándo y hasta cuándo queda el avión. Entre la llegada y ese inicio "
    "el avión puede hacer otro vuelo, salvo que el cliente exija exclusividad. Escala se puede sumar."
)
RETURN_HELP = "Fecha y hora de la vuelta. El aeropuerto se elige en Sale de."


async def run(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        ticket_type = await TicketTypeRepository(session).get_by_code("operation")
        if ticket_type is None:
            return report
        present = {field.key: field for field in ticket_type.fields}
        for spec in FIELDS:
            current = present.get(spec["key"])
            if current is None:
                session.add(
                    TicketTypeField(
                        type_id=ticket_type.id,
                        key=spec["key"],
                        label=spec["label"],
                        type=spec["type"],
                        required=False,
                        width="half",
                        catalog=spec["catalog"],
                        help=spec["help"],
                        edit_permission="operations.request",
                        sort_order=spec["sort_order"],
                    )
                )
                report.add("route_legs")
                continue
            if (
                current.label != spec["label"]
                or current.help != spec["help"]
                or current.catalog != spec["catalog"]
            ):
                current.label = spec["label"]
                current.help = spec["help"]
                current.catalog = spec["catalog"]
                report.add("route_legs")
        condition = present.get("service_condition")
        if condition is not None and condition.help != CONDITION_HELP:
            condition.help = CONDITION_HELP
            report.add("route_legs")
        returning = present.get("return_date")
        if returning is not None and returning.help != RETURN_HELP:
            returning.help = RETURN_HELP
            report.add("route_legs")
        await session.flush()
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
    print(f"route legs: {result.created or 'already applied'}")
