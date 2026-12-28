"""Read access follows the real operational roles, including direct API calls."""

from tests.e2e.attachments_support import attach
from tests.e2e.conftest import API, activate, create_user, role_by_code, role_id
from tests.e2e.tickets_support import TICKETS, children, make_expense, make_operation, ticket_url


async def test_roles_only_receive_their_operational_records(
    admin, accounting, maintenance, pilot, logged, uniq
):
    email = f"{uniq('copiloto')}@example.com"
    user = await create_user(admin, email, await role_id(admin, "copilot"), aircraft_id="YV2323")
    copilot, _ = await logged(email, await activate(admin, user["id"]))
    op = await make_operation(admin, title="Solicitud comercial privada")
    reports = await children(admin, op, type_code="technical_report")
    report = reports[0]
    admin_expense = await make_expense(accounting, op, amount=777)
    pilot_expense = await make_expense(pilot, op, amount=125)
    copilot_expense = await make_expense(copilot, op, amount=50)
    await attach(accounting, op, "manifiesto.pdf", field_key="manifest")

    expected = {
        "maintenance": (maintenance, {report["id"]}),
        "pilot": (pilot, {report["id"], pilot_expense["id"]}),
        "copilot": (copilot, {report["id"], copilot_expense["id"]}),
        "admin": (
            accounting,
            {report["id"], admin_expense["id"], pilot_expense["id"], copilot_expense["id"]},
        ),
    }
    for role, (api, allowed) in expected.items():
        assert (await api.get(ticket_url(op))).status_code == 200
        rows = await children(api, op)
        assert {row["id"] for row in rows} == allowed, role
        for item in (report, admin_expense, pilot_expense, copilot_expense):
            visible = item["id"] in allowed
            for suffix in ("", "history/", "attachments/", "extractions/"):
                response = await api.get(ticket_url(item, suffix))
                assert response.status_code == (200 if visible else 404), (
                    role,
                    suffix,
                    response.text,
                )
        closing = (await api.get(ticket_url(op, "closing/"))).json()
        assert {row["ticket_id"] for row in closing["expenses"]} == allowed - {report["id"]}
        assert (
            await api.get(f"{API}/reconciliation/", params={"period": "2026-12"})
        ).status_code == (200 if role == "admin" else 403)
        assert (await api.get(f"{API}/invoices/for-ticket/{op['id']}/")).status_code == (
            200 if role == "admin" else 403
        )

    technical = (await maintenance.get(ticket_url(op))).json()
    assert technical["title"] != op["title"]
    assert (
        not {"origin", "destination", "passengers", "expenses_rendered"}
        & technical["payload"].keys()
    )
    assert technical["client_id"] is None and not technical["files"]
    assert (await maintenance.get(ticket_url(op, "attachments/"))).json() == []
    assert (await maintenance.get(ticket_url(op, "passengers/"))).status_code == 403
    assert (await pilot.get(ticket_url(op, "passengers/"))).status_code == 200
    assert (await copilot.get(ticket_url(op, "passengers/"))).status_code == 200
    for crew in (pilot, copilot):
        assert (await crew.get(f"{API}/clients/")).status_code == 403
        assert (await crew.get(f"{API}/persons/")).status_code == 200
    assert (await maintenance.get(ticket_url(op, "closing/"))).json()["supports"] == []

    hangar = await admin.post(
        TICKETS,
        json={"type_code": "hangar_incident", "payload": {"description": "Hallazgo de hangar"}},
    )
    assert hangar.status_code == 201, hangar.text
    for api in (pilot, copilot):
        assert (await api.get(ticket_url(hangar.json()))).status_code == 404
        assert (
            await api.post(
                TICKETS,
                json={"type_code": "hangar_incident", "payload": {"description": "Fuera de área"}},
            )
        ).status_code == 403
    assert (await maintenance.get(ticket_url(hangar.json()))).status_code == 200
    assert (await accounting.get(ticket_url(hangar.json()))).status_code == 404

    # An existing broad revocation must still apply after migrating to derived grants.
    role = await role_by_code(admin, "copilot")
    url = f"{API}/roles/{role['id']}/"
    assert (
        await admin.patch(url, json={"permissions": [*role["permissions"], "tickets.view"]})
    ).status_code == 200
    revoked = await admin.patch(
        f"{API}/users/{user['id']}/", json={"revoked_permissions": ["tickets.view"]}
    )
    assert revoked.status_code == 200, revoked.text
    assert (await admin.patch(url, json={"permissions": role["permissions"]})).status_code == 200
    assert (await copilot.get(TICKETS)).status_code == 403


async def test_calendar_keeps_private_reminders_out_of_other_roles(accounting, maintenance, pilot):
    from datetime import datetime, timedelta, timezone

    start = datetime.now(timezone.utc) + timedelta(days=1)
    response = await accounting.post(
        f"{API}/calendar/",
        json={
            "title": "Conciliación privada",
            "notes": "Información financiera interna",
            "starts_at": start.isoformat(),
        },
    )
    assert response.status_code == 201, response.text
    event = response.json()
    params = {
        "start": (start - timedelta(hours=1)).isoformat(),
        "end": (start + timedelta(hours=1)).isoformat(),
    }
    for api in (maintenance, pilot):
        listed = await api.get(f"{API}/calendar/", params=params)
        assert listed.status_code == 200, listed.text
        assert event["id"] not in {item["id"] for item in listed.json()}
        assert (
            await api.patch(f"{API}/calendar/{event['id']}/", json={"notes": "Intento"})
        ).status_code == 404
    assert event["id"] in {
        item["id"] for item in (await accounting.get(f"{API}/calendar/", params=params)).json()
    }


async def test_four_roles_can_write_only_their_own_duties(
    admin, accounting, maintenance, pilot, logged, uniq
):
    email = f"{uniq('copiloto')}@example.com"
    user = await create_user(admin, email, await role_id(admin, "copilot"), aircraft_id="YV2323")
    copilot, _ = await logged(email, await activate(admin, user["id"]))
    op = await make_operation(admin)
    report = (await children(admin, op, type_code="technical_report"))[0]

    for api in (pilot, copilot):
        assert (
            await api.patch(
                ticket_url(report), json={"payload": {"description": "Novedad de vuelo"}}
            )
        ).status_code == 200
        assert (
            await api.patch(ticket_url(report), json={"payload": {"requires_workshop": True}})
        ).status_code == 403
        assert (
            await api.patch(ticket_url(op), json={"payload": {"expenses_rendered": True}})
        ).status_code == 403
        assert (
            await api.patch(ticket_url(op), json={"status_code": "cancelled"})
        ).status_code == 403

    assert (
        await maintenance.patch(ticket_url(report), json={"payload": {"requires_workshop": True}})
    ).status_code == 200
    assert (
        await maintenance.patch(
            ticket_url(report), json={"payload": {"description": "Cambio ajeno"}}
        )
    ).status_code == 403
    assert (
        await maintenance.patch(ticket_url(op), json={"payload": {"expenses_rendered": True}})
    ).status_code == 403
    assert (
        await maintenance.patch(ticket_url(op), json={"status_code": "cancelled"})
    ).status_code == 403

    expense = await make_expense(accounting, op, amount=100)
    assert (
        await accounting.patch(ticket_url(expense), json={"payload": {"amount": 120}})
    ).status_code == 200
    assert (
        await accounting.patch(ticket_url(op), json={"payload": {"expenses_rendered": True}})
    ).status_code == 200
    assert (
        await accounting.patch(ticket_url(report), json={"payload": {"requires_workshop": False}})
    ).status_code == 403
    assert (
        await accounting.patch(ticket_url(op), json={"payload": {"dispatcher": "Otro responsable"}})
    ).status_code == 403
    assert (
        await accounting.patch(ticket_url(op), json={"status_code": "cancelled"})
    ).status_code == 403
    assert (
        await accounting.request("PUT", ticket_url(op, "passengers/"), json={"passengers": []})
    ).status_code == 403

    permit_payload = {
        "type_code": "inac_permit",
        "parent_id": op["id"],
        "payload": {"scope": "domestic"},
    }
    refused = await pilot.post(
        TICKETS, json={**permit_payload, "payload": {"scope": "domestic", "navaid_paid": True}}
    )
    assert refused.status_code == 403, refused.text
    permit = await pilot.post(TICKETS, json=permit_payload)
    assert permit.status_code == 201, permit.text
    assert (
        await accounting.patch(ticket_url(permit.json()), json={"payload": {"navaid_paid": True}})
    ).status_code == 200
    for api in (pilot, copilot):
        assert (
            await api.patch(ticket_url(permit.json()), json={"payload": {"navaid_paid": False}})
        ).status_code == 403
    assert (
        await accounting.patch(
            ticket_url(permit.json()), json={"payload": {"scope": "international"}}
        )
    ).status_code == 403
