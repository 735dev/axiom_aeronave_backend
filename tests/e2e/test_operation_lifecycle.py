"""One operation from the management request to its signed closing, using real role boundaries."""

import pytest

from tests.e2e.attachments_support import attach, readable_png, record_payment
from tests.e2e.closing_support import closing, decide, set_signature, technical_reports
from tests.e2e.test_passengers import manifest, person, put
from tests.e2e.tickets_support import (
    make_expense,
    make_operation,
    patch,
    post_expense,
    ticket_url,
)


async def associate(api, expense, receipt):
    return await api.post(
        ticket_url(expense, "attachments/from-operation/"), json={"file_id": receipt["id"]}
    )


@pytest.mark.parametrize("uses_fbo", [False, True])
async def test_real_operation_lifecycle(
    general, pilot, ground, maintenance, accounting, avsec, uses_fbo
):
    op = await make_operation(general, title="Operación integral de prueba")
    passenger = person("Pasajera de prueba")
    initial = await put(general, op, [passenger])
    assert initial.status_code == 200, initial.text
    uploaded = await attach(general, op, "cedula.pdf", field_key="passenger_document")
    document = uploaded["files"][-1]
    passenger["documents"] = [
        {"kind": "cedula", "number": passenger["document"], "attachment_id": document["id"]}
    ]
    assert (await put(general, op, [passenger])).status_code == 200

    plan = {
        "planned_fuel": 450,
        "crew_inspection": True,
        "dosa_noted": True,
    }
    if uses_fbo:
        instruction = await patch(
            general, op, payload={"fbo_processed": True, "fbo_name": "caracas_flight_service"}
        )
        assert instruction.status_code == 200, instruction.text
    planned = await patch(pilot, op, payload=plan)
    assert planned.status_code == 200, planned.text
    assert (await decide(pilot, op, "planning")).status_code == 201
    assert (
        await patch(
            ground, op, payload={"fuel_requested": True, "fuel_quantity": 450, "tow_count": 2}
        )
    ).status_code == 200
    fuel = await attach(ground, op, "fuel.pdf", field_key="fuel_slip_file")
    assert (await decide(ground, op, "ground")).status_code == 201
    assert (await decide(pilot, op, "preflight")).status_code == 201
    if uses_fbo:
        assert (await decide(avsec, op, "avsec")).status_code == 201

    proofs = {
        "dosa": ("dosa_payment_file", 25),
        "per_diem": ("per_diem_invoice", 120),
    }
    receipts = [("fuel", fuel["files"][-1], 450)]
    amounts = []
    for concept, (key, amount) in proofs.items():
        uploaded = await attach(pilot, op, f"{concept}.pdf", field_key=key)
        receipts.append((concept, uploaded["files"][-1], amount))
    if not uses_fbo:
        uploaded = await attach(ground, op, "suministros.pdf", field_key="cost_invoice")
        receipts.append(("supplies", uploaded["files"][-1], 40))

    report = (await technical_reports(pilot, op))[0]
    confirmed = await patch(
        pilot, op, payload={"actual_departure": "08:00", "actual_arrival": "10:15"}
    )
    assert confirmed.status_code == 200, confirmed.text
    assert (await put(pilot, op, [{**passenger, "traveled": True}])).status_code == 200
    assert (await manifest(general, op))[0]["traveled"] is True
    assert (await decide(pilot, op, "requirements")).status_code == 201
    assert (
        await patch(
            pilot,
            report,
            payload={"has_finding": False, "description": "Sin novedad durante el vuelo."},
        )
    ).status_code == 200
    reported = await decide(pilot, report, "report")
    assert reported.status_code == 201, reported.text
    assert reported.json()["status_code"] == "no_findings", reported.text
    assert (
        await patch(maintenance, op, payload={"aircraft_availability": "available"})
    ).status_code == 200
    assert (await decide(maintenance, op, "technical")).status_code == 201

    before = await closing(accounting, op)
    assert any(blocker["kind"] == "unassigned_receipt" for blocker in before["blockers"])
    expenses = []
    for concept, receipt, amount in receipts:
        expense = await make_expense(accounting, op, concept=concept, amount=amount, currency="USD")
        expenses.append(expense)
        amounts.append(amount)
        assert (await decide(accounting, expense, "verify")).status_code == 422
        linked = await associate(accounting, expense, receipt)
        assert linked.status_code == 200, linked.text
        assert (
            linked.json()["files"][0]["storage"]["document_id"] == receipt["storage"]["document_id"]
        )
        repeated = await associate(accounting, expense, receipt)
        assert repeated.status_code == 200 and len(repeated.json()["files"]) == 1
    repeat_expense = await make_expense(accounting, op, concept="dosa", amount=1)
    assert (await associate(accounting, repeat_expense, receipts[0][1])).status_code == 422
    assert (await decide(accounting, repeat_expense, "verify", "rejected")).json()[
        "status_code"
    ] == "rejected"
    towing = await make_expense(ground, op, concept="towing", amount=60)
    expenses.append(towing)
    amounts.append(60)
    direct = await make_expense(pilot, op, concept="transfer", amount=35)
    receipt_ticket = await attach(pilot, direct, "traslado.png", content=readable_png(low=True))
    receipt = receipt_ticket["files"][-1]
    assert (await decide(accounting, direct, "verify")).status_code == 422
    pinned = {
        "amount": 35,
        "currency": "USD",
        "expense_date": direct["accounting_date"],
        "concept": "transfer",
    }
    fields = [
        {"key": field["key"], "value": pinned.get(field["key"], field["value"])}
        for field in receipt["extraction"]["fields"]
    ]
    reviewed = await accounting.post(
        ticket_url(direct, f"attachments/{receipt['id']}/validate/"),
        json={"fields": fields, "confirmed": [field["key"] for field in fields]},
    )
    assert reviewed.status_code == 200, reviewed.text
    expenses.append(direct)
    amounts.append(35)
    assert (await patch(pilot, direct, status_code="verified")).status_code == 403
    assert (await decide(accounting, op, "administration")).status_code == 422
    open_summary = await closing(accounting, op)
    assert any(blocker["kind"] == "unresolved_child" for blocker in open_summary["blockers"])
    for expense in expenses:
        if expense["payload"].get("concept") != "towing":
            await record_payment(accounting, expense)
        verified = await decide(accounting, expense, "verify")
        assert verified.status_code == 201, verified.text
        assert verified.json()["status_code"] == "verified"

    assert (await patch(accounting, op, payload={"expenses_rendered": True})).status_code == 200
    assert (await decide(accounting, op, "administration")).status_code == 201
    for api, step in [
        (pilot, "sign_captain"),
        (maintenance, "sign_maintenance"),
        (general, "sign_general"),
    ] + ([(avsec, "sign_avsec")] if uses_fbo else []):
        await set_signature(api)
        signed = await decide(api, op, step)
        assert signed.status_code == 201, signed.text
    summary = await closing(accounting, op)
    assert summary["ready"], summary["blockers"]
    result = await patch(general, op, status_code="closed")
    assert result.status_code == 200, result.text
    assert result.json()["status_code"] == "closed"
    final = await closing(accounting, op)
    assert final["closed"] and final["stamp"]["has_signature"]
    assert len(final["stamp"]["signatures"]) == (4 if uses_fbo else 3)
    assert sum(row["amount"] for row in final["expenses"] if row["counts"]) == sum(amounts)
    assert final["stamp"]["files_count"] == len(final["supports"])
    assert final["stamp"]["files_count"] == len(receipts) + 2 + sum(
        expense["payload"].get("concept") != "towing" for expense in expenses
    )  # passenger document, direct expense, and payment receipts
    assert (await post_expense(accounting, op)).status_code == 409
    # The pilot can retrieve the receipt they submitted, while the
    # administrative expense stays within the accounting role's scope.
    assert (await pilot.get(ticket_url(expenses[0], "attachments/"))).status_code == 404
    assert (
        await pilot.get(ticket_url(direct, f"attachments/{receipt['id']}/download/"))
    ).status_code == 200
    administrative_file = await associate_read(accounting, expenses[0])
    assert (
        await accounting.get(
            ticket_url(expenses[0], f"attachments/{administrative_file['id']}/download/")
        )
    ).status_code == 200


async def associate_read(api, expense):
    response = await api.get(ticket_url(expense, "attachments/"))
    assert response.status_code == 200, response.text
    return response.json()[0]
