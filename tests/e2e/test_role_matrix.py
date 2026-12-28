"""Seeded roles against the scope's role matrix (Alcance_fase1.md, table of roles).

Maintenance "responds to technical reports" (the corrective action is gated by the field
permission `tickets.edit.technical_report`); Administration "reconciles the period".
"""

import random

from tests.e2e.attachments_support import child_of
from tests.e2e.conftest import API, activate, create_user, role_id
from tests.e2e.tickets_support import FUTURE_DAY, make_operation, post_expense, ticket_url


class TestGeneralOpensTheOperation:
    async def test_crew_cannot_open_the_operation_but_may_record_its_expense(self, ops, general):
        refused = await ops.post(
            f"{API}/tickets/",
            json={"type_code": "operation", "title": "No", "payload": {"date": FUTURE_DAY}},
        )
        assert refused.status_code == 403
        opened = await general.post(
            f"{API}/tickets/",
            json={
                "type_code": "operation",
                "title": "Requerimiento",
                "payload": {
                    "date": FUTURE_DAY,
                    "origin": "SVMI",
                    "destination": "PZO",
                    "aircraft": "YV2323",
                    "departure_time": "08:00",
                },
            },
        )
        assert opened.status_code == 201, opened.text
        expense = await post_expense(ops, opened.json())
        assert expense.status_code == 201, expense.text


class TestMaintenanceAnswersTechnicalReports:
    async def test_the_role_holds_the_per_type_field_permission(self, admin):
        roles = (await admin.get(f"{API}/roles/", params={"limit": 100})).json()["data"]
        role = next(r for r in roles if r["code"] == "maintenance")
        assert "tickets.edit.technical_report" in role["permissions"]

    async def test_maintenance_fills_the_corrective_action_the_pilot_cannot(
        self, maintenance, pilot, ops
    ):
        op = await make_operation(ops)
        report = await child_of(pilot, op, "technical_report")
        answer = {"payload": {"corrective_action": "Cambio de filtro"}}
        refused = await pilot.patch(ticket_url(report), json=answer)
        assert refused.status_code == 403
        done = await maintenance.patch(ticket_url(report), json=answer)
        assert done.status_code == 200, done.text
        assert done.json()["payload"]["corrective_action"] == "Cambio de filtro"

    async def test_it_does_not_open_the_other_derived_permissions(self, maintenance):
        me = (await maintenance.get(f"{API}/auth/me/")).json()
        held = set(me["permissions"])
        assert "tickets.edit.technical_report" in held
        # Its only ticket to open is the hangar incident (client answer, 28 Dec 2026).
        assert {p for p in held if p.startswith("tickets.create.")} == {
            "tickets.create.hangar_incident"
        }


class TestAdministrationReconcilesThePeriod:
    async def test_the_role_holds_the_close_permission_and_the_report_view(self, admin):
        roles = (await admin.get(f"{API}/roles/", params={"limit": 100})).json()["data"]
        role = next(r for r in roles if r["code"] == "admin")
        assert {"reconciliation.close", "analytics.view"} <= set(role["permissions"])

    async def test_administration_reads_the_report_and_may_close(self, accounting):
        # A month no other test writes expenses in (the database is shared across the suite).
        period = f"{random.randint(1950, 1999)}-{random.randint(1, 12):02d}"
        report = await accounting.get(f"{API}/reconciliation/", params={"period": period})
        assert report.status_code == 200, report.text
        closed = await accounting.post(f"{API}/reconciliation/close/", json={"period": period})
        assert closed.status_code in (200, 201), closed.text

    async def test_other_seeded_roles_still_cannot_close(self, pilot, maintenance, ground):
        for api in (pilot, maintenance, ground):
            r = await api.post(f"{API}/reconciliation/close/", json={"period": "1949-04"})
            assert r.status_code == 403


async def test_module_permissions_match_each_seeded_role(
    admin, general, accounting, pilot, maintenance, ground, avsec, logged, uniq
):
    email = f"{uniq('copiloto')}@example.com"
    user = await create_user(admin, email, await role_id(admin, "copilot"), aircraft_id="YV2323")
    copilot, _ = await logged(email, await activate(admin, user["id"]))

    operational = {"tickets", "notifications", "calendar"}
    crew = operational | {"catalogs", "persons", "passengers"}
    financial = operational | {"analytics", "reconciliation", "clients", "persons", "passengers"}
    endpoints = {
        "tickets": f"{API}/tickets/?limit=1",
        "notifications": f"{API}/notifications/?limit=1",
        "users": f"{API}/users/?limit=1",
        "roles": f"{API}/roles/?limit=1",
        "catalogs": f"{API}/catalogs/",
        "analytics": f"{API}/tickets/totals/",
        "audit": f"{API}/audit/?limit=1",
        "passengers": f"{API}/passengers/search/?q=abc",
        "review": f"{API}/attachments/pending/?limit=1",
        "reconciliation": f"{API}/reconciliation/?period=2026-12",
        "rules": f"{API}/rules/",
        "clients": f"{API}/clients/?limit=1",
        "persons": f"{API}/persons/?limit=1",
        "calendar": f"{API}/calendar/",
    }
    expected = [
        (admin, set(endpoints)),
        (general, financial),
        (accounting, financial | {"review"}),
        (pilot, crew),
        (copilot, crew),
        (maintenance, operational | {"catalogs"}),
        (ground, operational),
        (avsec, operational),
    ]
    for api, allowed in expected:
        me = (await api.get(f"{API}/auth/me/")).json()
        held = set(me["permissions"])
        modules = (await api.get(f"{API}/modules/")).json()
        eligible = {
            module["code"]
            for module in modules
            if module["menu_permission"] in held
            or any(code.startswith(module["menu_permission"] + ".") for code in held)
        }
        assert eligible == allowed, (me["user"]["role_code"], eligible, allowed)
        for key, path in endpoints.items():
            response = await api.get(path)
            assert response.status_code == (200 if key in allowed else 403), (
                me["user"]["role_code"],
                key,
                response.status_code,
                response.text,
            )

    # Reference choices remain available in operational forms without opening Catalogs.
    for api in (ground, avsec, accounting, general):
        allowed = await api.get(f"{API}/catalog-items/?catalog=airports&is_active=true")
        assert allowed.status_code == 200
        assert (await api.get(f"{API}/catalog-items/?catalog=airports")).status_code == 403
    assert (
        await maintenance.get(f"{API}/catalog-items/?catalog=expense_concepts")
    ).status_code == 403
    assert (await maintenance.get(f"{API}/catalog-items/?catalog=aircrafts")).status_code == 200


async def test_receipt_validation_is_separate_from_ticket_editing(
    admin, accounting, pilot, maintenance, ground, avsec
):
    op = await make_operation(admin)
    expense = (await post_expense(pilot, op, amount=100)).json()
    reading = await pilot.post(
        ticket_url(expense, "extractions/"),
        json={"fields": [{"key": "amount", "value": 100, "confidence": "high"}]},
    )
    assert reading.status_code == 201, reading.text
    path = ticket_url(expense, f"extractions/{reading.json()['id']}/validate/")
    for api in (pilot, maintenance, ground, avsec):
        assert (await api.post(path, json={})).status_code == 403
        assert (
            await api.post(
                ticket_url(expense, "attachments/00000000-0000-0000-0000-000000000000/validate/"),
                json={},
            )
        ).status_code == 403
    assert (await accounting.post(path, json={})).status_code == 200


async def test_ground_and_avsec_only_read_work_tickets_in_their_scope(admin, pilot, ground, avsec):
    from tests.e2e.test_clients import create_client

    client = await create_client(admin)
    op = await make_operation(admin, title="Cliente de prueba")
    linked = await admin.patch(ticket_url(op), json={"client_id": client["id"]})
    assert linked.status_code == 200
    own_expense = (await post_expense(ground, op, amount=42)).json()
    other_expense = (await post_expense(pilot, op, amount=23)).json()
    for api in (ground, avsec):
        detail = (await api.get(ticket_url(op))).json()
        assert detail["client_name"] is None
        assert detail["title"] != op["title"]
        assert "origin" not in detail["payload"]
        assert (await api.get(ticket_url(other_expense))).status_code == 404
    assert (await ground.get(ticket_url(own_expense))).status_code == 200
    assert (await avsec.get(ticket_url(own_expense))).status_code == 404
