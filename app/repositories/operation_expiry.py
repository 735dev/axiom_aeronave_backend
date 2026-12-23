"""Operations still «Programada» after their day: the expiry sweep's reads and writes.

Unscoped on purpose: the sweep is a system job, not a request. Each move leaves a
status change in the ticket's audit trail under the system actor.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.audit import AuditAction, AuditEntity
from app.config.tickets import OPERATION_EXPIRED, OPERATION_PLANNED, OPERATION_TYPE_CODE
from app.models.ticket import Ticket, TicketType, TicketTypeStatus
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.utils.audit_context import SYSTEM_ACTOR

ISO_DAY = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"


class OperationExpiryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _status(self, code: str) -> TicketTypeStatus | None:
        query = (
            select(TicketTypeStatus)
            .join(TicketType, TicketType.id == TicketTypeStatus.type_id)
            .where(TicketType.code == OPERATION_TYPE_CODE, TicketTypeStatus.code == code)
        )
        return (await self.session.execute(query)).scalars().first()

    async def expire_before(self, today: date) -> list[str]:
        """Codes of the operations it moved. Does not commit."""
        planned = await self._status(OPERATION_PLANNED)
        blocked = await self._status("flight_blocked")
        expired = await self._status(OPERATION_EXPIRED)
        if planned is None or expired is None:
            return []
        when = Ticket.payload["date"].astext
        query = (
            select(Ticket)
            .where(
                Ticket.status_id.in_(
                    [planned.id, blocked.id] if blocked is not None else [planned.id]
                ),
                when.op("~")(ISO_DAY),
                when < today.isoformat(),
            )
            .order_by(Ticket.code)
            .with_for_update(skip_locked=True)
        )
        tickets = list((await self.session.execute(query)).scalars().all())
        audit = AuditEventRepository(self.session)
        for ticket in tickets:
            before = ticket.status.name
            ticket.status_id = expired.id
            await audit.append(
                AuditEntry(
                    action=AuditAction.STATUS_CHANGE,
                    entity=AuditEntity.TICKET,
                    entity_id=str(ticket.id),
                    entity_label=ticket.code,
                    summary=(
                        f"{ticket.code} expiró: su fecha ({ticket.payload.get('date')}) pasó "
                        f"sin iniciarse. {before} → {expired.name}"
                    ),
                    changes=[
                        {
                            "field": "status_code",
                            "label": "Estado",
                            "from": before,
                            "to": expired.name,
                        }
                    ],
                    actor=SYSTEM_ACTOR,
                )
            )
        if tickets:
            await self.session.flush()
        return [ticket.code for ticket in tickets]
