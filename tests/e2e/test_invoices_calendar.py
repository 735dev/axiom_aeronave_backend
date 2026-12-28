"""Invoices that group operations, and calendar events with their reminder."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest_asyncio

from tests.e2e.closing_support import me
from tests.e2e.conftest import API
from tests.e2e.test_clients import create_client
from tests.e2e.tickets_support import make_operation, patch

INVOICES = f"{API}/invoices/"
CALENDAR = f"{API}/calendar/"


@pytest_asyncio.fixture
async def billing(logged):
    api, _ = await logged("admin@transvalor.com")
    return api


async def billed_operation(general, client: dict) -> dict:
    op = await make_operation(general)
    linked = await patch(general, op, client_id=client["id"])
    assert linked.status_code == 200, linked.text
    return op


def codes(invoice: dict) -> set[str]:
    return {line["code"] for line in invoice["tickets"]}


class TestInvoices:
    async def test_operations_enter_and_leave_an_invoice(self, admin, billing):
        client = await create_client(admin)
        first, second = [await billed_operation(admin, client) for _ in range(2)]
        created = await billing.post(INVOICES, json={"ticket_ids": [first["id"]], "note": " Mayo "})
        assert created.status_code == 201, created.text
        invoice = created.json()
        assert invoice["client_name"] == client["full_name"] and invoice["note"] == "Mayo"
        assert codes(invoice) == {first["code"]}

        left = await billing.get(f"{INVOICES}candidates/", params={"client_id": client["id"]})
        assert [row["code"] for row in left.json()] == [second["code"]]

        lines = f"{INVOICES}{invoice['id']}/tickets/"
        added = await billing.post(lines, json={"ticket_id": second["id"]})
        assert added.status_code == 200, added.text
        assert codes(added.json()) == {first["code"], second["code"]}

        removed = await billing.delete(f"{lines}{first['id']}/")
        assert removed.status_code == 200, removed.text
        assert codes(removed.json()) == {second["code"]}
        lookup = await billing.get(f"{INVOICES}for-ticket/{first['id']}/")
        assert lookup.json()["invoice"] is None

        last = await billing.delete(f"{lines}{second['id']}/")
        assert last.status_code == 422, last.text

    async def test_an_operation_is_invoiced_once(self, admin, billing):
        op = await billed_operation(admin, await create_client(admin))
        body = {"ticket_ids": [op["id"]]}
        assert (await billing.post(INVOICES, json=body)).status_code == 201
        assert (await billing.post(INVOICES, json=body)).status_code == 422

    async def test_the_pilot_does_not_invoice(self, admin, pilot):
        op = await billed_operation(admin, await create_client(admin))
        refused = await pilot.post(INVOICES, json={"ticket_ids": [op["id"]]})
        assert refused.status_code == 403


class TestCalendar:
    async def test_a_due_reminder_reaches_the_assignee_once(self, admin, billing):
        op = await make_operation(admin)
        assignee = await me(billing)
        people = (await admin.get(f"{CALENDAR}people/")).json()
        assert assignee["id"] in {person["id"] for person in people}
        title = f"Revisar {uuid.uuid4().hex[:8]}"
        start = datetime.now(timezone.utc) + timedelta(minutes=5)
        created = await admin.post(
            CALENDAR,
            json={
                "title": title,
                "starts_at": start.isoformat(),
                "remind_minutes": 30,
                "ticket_id": op["id"],
                "assignee_ids": [assignee["id"]],
            },
        )
        assert created.status_code == 201, created.text
        event = created.json()
        assert [person["id"] for person in event["assignees"]] == [assignee["id"]]

        for _ in range(2):
            listed = await admin.get(CALENDAR)
            assert listed.status_code == 200, listed.text
        notices = (await billing.get(f"{API}/notifications/", params={"limit": 100})).json()["data"]
        assert len([row for row in notices if row["title"] == title]) == 1

        moved = await admin.patch(f"{CALENDAR}{event['id']}/", json={"title": f"{title} bis"})
        assert moved.status_code == 200 and moved.json()["title"] == f"{title} bis"
        assert (await admin.delete(f"{CALENDAR}{event['id']}/")).status_code == 204
        assert event["id"] not in {row["id"] for row in (await admin.get(CALENDAR)).json()}

    async def test_an_unknown_assignee_is_refused(self, admin):
        start = datetime.now(timezone.utc) + timedelta(days=1)
        body = {
            "title": "Sin responsable",
            "starts_at": start.isoformat(),
            "assignee_ids": [str(uuid.uuid4())],
        }
        assert (await admin.post(CALENDAR, json=body)).status_code == 422
