"""Gerencia General opens the operation and seals the counting close."""

from tests.e2e.closing_support import ready_operation, sign
from tests.e2e.conftest import API
from tests.e2e.tickets_support import (
    OPERATION,
    TICKETS,
    get_ticket,
    make_operation,
    next_departure,
    patch,
)


def _open(title: str = "Requerimiento") -> dict:
    return {
        "type_code": "operation",
        "title": title,
        "payload": {**OPERATION, "departure_time": next_departure()},
    }


class TestWhoOpens:
    async def test_general_management_opens_and_planning_stays_for_operations(self, general, ops):
        created = (await general.post(TICKETS, json=_open())).json()
        assert created["status_code"] == "planned"
        assert created["decisions"] == []
        assert created["created_by"] == "Gerencia General"
        planning = await ops.post(
            f"{TICKETS}{created['id']}/decisions/",
            json={"step_code": "planning", "decision": "done"},
        )
        assert planning.status_code == 201, planning.text
        assert planning.json()["status_code"] == "planned"

    async def test_operations_cannot_open_one(self, ops):
        assert (await ops.post(TICKETS, json=_open("No"))).status_code == 403

    async def test_general_corrects_the_ticket_and_does_not_record_planning(self, general):
        op = await make_operation(general)
        moved = await patch(general, op, payload={"departure_time": "09:15"})
        assert moved.status_code == 200, moved.text
        assert moved.json()["payload"]["departure_time"] == "09:15"
        # tickets.correct cambia un dato. No registra el paso de la tripulación.
        instruction = await patch(general, op, payload={"fbo_processed": True})
        assert instruction.status_code == 200, instruction.text
        step = await general.post(
            f"{TICKETS}{op['id']}/decisions/",
            json={"step_code": "planning", "decision": "done"},
        )
        assert step.status_code == 403


class TestWhoCloses:
    async def test_only_general_management_seals_a_ready_operation(self, ops, accounting):
        op = await ready_operation(ops)
        await sign(ops, op)
        assert (await patch(ops, op, status_code="closed")).status_code == 403
        refused = await patch(accounting, op, status_code="closed")
        assert refused.status_code == 403
        assert "Gerencia General" in refused.json()["detail"]
        assert (await get_ticket(ops, op))["status_code"] != "closed"

    async def test_general_management_waits_for_the_work_and_then_seals(self, ops, general):
        op = await ready_operation(ops)
        early = await patch(general, op, status_code="closed")
        assert early.status_code == 422
        await sign(ops, op)
        sealed = await patch(general, op, status_code="closed")
        assert sealed.status_code == 200, sealed.text
        assert sealed.json()["status_code"] == "closed"

    async def test_the_crew_cannot_cancel(self, pilot):
        op = await make_operation(pilot)
        assert (await patch(pilot, op, status_code="cancelled")).status_code == 403

    async def test_administration_cannot_cancel_an_operation(self, accounting, general):
        op = await make_operation(general)
        refused = await patch(accounting, op, status_code="cancelled")
        assert refused.status_code == 403
        assert "Gerencia General" in refused.json()["detail"]
        assert (await get_ticket(accounting, op))["status_code"] == "planned"

    async def test_general_management_can_cancel(self, general):
        op = await make_operation(general)
        cancelled = await patch(general, op, status_code="cancelled")
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["status_code"] == "cancelled"
