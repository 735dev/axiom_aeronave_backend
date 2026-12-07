"""Fields the 26 Nov flowchart still did not have on the ticket.

`python -m app.scripts.apply_flowchart`. Idempotent. The seed does not overwrite
an existing type, so a database that already has the operation needs this.

What this adds, and nothing else:
- operations marks the crew's 360, that DOSA and the departure fee were noted,
  the planned fuel in litres, and whether there are international expenses;
- ground marks the three round-trip tows from the slide, ice and catering, and
  hydration by headcount;
- the pilot marks that the expenses were handed over;
- maintenance marks its own 360, the preflight and the postflight.

Amounts stay on the expense. The quotation, the viáticos calculation and the
special INAC permit are not part of this change.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.ticket_type import TicketTypeRepository
from app.scripts.apply_aircraft_catalogs import _as_dict
from app.scripts.init import SeedReport
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.type_schema import normalize_fields

logger = logging.getLogger(__name__)

_TOW_LEGS = [
    {"value": "hangar_platform", "label": "Hangar / plataforma, ida y vuelta"},
    {"value": "hangar_fuel", "label": "Hangar / combustible, ida y vuelta"},
    {"value": "platform_fuel", "label": "Plataforma / combustible, ida y vuelta"},
]


def _field(**values: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "required": False,
        "width": "half",
        "help": None,
        "options": None,
        "catalog": None,
        "read_only": False,
        "role": None,
        "depends_on": None,
        "view_permission": None,
        "edit_permission": None,
        "step_code": None,
    }
    row.update(values)
    return row


OPERATION_FIELDS = [
    _field(
        key="crew_inspection",
        label="Inspección de 360° de la tripulación",
        type="checkbox",
        step_code="requirements",
        help="La hace la tripulación. Mantenimiento registra la suya en el reporte técnico.",
    ),
    _field(
        key="dosa_noted",
        label="DOSA anotado",
        type="checkbox",
        step_code="planning",
        edit_permission="operations.instruction",
        help="Se marca aquí. El monto va en el gasto.",
    ),
    _field(
        key="departure_fee_noted",
        label="Tasa de salida anotada",
        type="checkbox",
        step_code="planning",
        edit_permission="operations.instruction",
        help="Se marca aquí. El monto lo carga administración en el gasto.",
    ),
    _field(
        key="planned_fuel",
        label="Combustible previsto",
        type="integer",
        step_code="planning",
        edit_permission="operations.instruction",
        help="Litros según la ruta. El precio no se escribe aquí.",
    ),
    _field(
        key="international_expenses",
        label="Gastos internacionales",
        type="checkbox",
        step_code="planning",
        edit_permission="operations.instruction",
        help="Cuando la operación es internacional. El monto va en el gasto.",
    ),
    _field(
        key="tow_legs",
        label="Tramos de remolque previstos",
        type="checkbox_group",
        width="full",
        step_code="ground",
        options=_TOW_LEGS,
        help=(
            "Los tres de la lámina. Taller, OMA, un solo sentido o un remolque sin vuelo "
            "se agregan en Remolques, un tramo por línea."
        ),
    ),
    _field(
        key="ice_catering_checked",
        label="Hielo y catering revisados",
        type="checkbox",
        step_code="ground",
    ),
    _field(
        key="hydration_snacks",
        label="Hidratación y snacks según las personas",
        type="checkbox",
        step_code="ground",
    ),
    _field(
        key="expenses_rendered",
        label="Gastos rendidos",
        type="checkbox",
        step_code="technical",
        help=(
            "Postvuelo marca que la rendición está lista. El cálculo de viáticos "
            "y la factura con montos los hace el otro sistema."
        ),
    ),
]

REPORT_FIELDS = [
    _field(
        key="inspection_360",
        label="Inspección de 360°",
        type="checkbox",
        step_code="diagnosis",
        help="La de mantenimiento. La de la tripulación queda en la operación.",
    ),
    _field(
        key="preflight_check",
        label="Verificación prevuelo",
        type="checkbox",
        step_code="diagnosis",
    ),
    _field(
        key="postflight_check",
        label="Verificación postvuelo",
        type="checkbox",
        step_code="diagnosis",
    ),
]


async def _append(
    session: AsyncSession, type_code: str, additions: list[dict[str, Any]], report: SeedReport
) -> None:
    types = TicketTypeRepository(session)
    record = await types.get_by_code(type_code)
    if record is None:
        return
    current = sorted(record.fields, key=lambda field: field.sort_order)
    rows = [_as_dict(field) for field in current]
    present = {row["key"] for row in rows}
    missing = [field for field in additions if field["key"] not in present]
    if not missing:
        return
    await types.replace_collections(record, normalize_fields([*rows, *missing]), None, None)
    report.add(f"{type_code}_flowchart")


async def run_upgrade(session: AsyncSession) -> SeedReport:
    report = SeedReport()
    with without_audit():
        await _append(session, "operation", OPERATION_FIELDS, report)
        await _append(session, "technical_report", REPORT_FIELDS, report)
    if report.total:
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.TICKET_TYPE,
                entity_id="flowchart",
                entity_label="Flujograma de la operación",
                summary="La operación y el reporte técnico reciben las marcas del flujograma",
                actor=SYSTEM_ACTOR,
            )
        )
    return report


async def main() -> SeedReport:
    async with database.AsyncSessionFactory() as session:
        report = await run_upgrade(session)
        await session.commit()
    await database.close_db()
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = asyncio.run(main())
    print(f"flowchart: {result.created or 'already applied'}")
