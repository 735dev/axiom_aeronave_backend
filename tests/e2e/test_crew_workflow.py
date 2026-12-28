"""Role handoffs from fuel and preflight to the technical report and rendition."""

import pytest

from tests.e2e.attachments_support import attach, upload, record_payment
from tests.e2e.closing_support import decide, read_receipt, technical_reports
from tests.e2e.conftest import API, activate, create_user, role_id
from tests.e2e.tickets_support import make_expense, make_operation, patch, ticket_url


async def test_inac_can_be_archived_before_enabling_the_flag(general):
    op = await make_operation(general)
    permit = await attach(general, op, "permiso.pdf", field_key="inac_permit_file")
    assert permit["files"][-1]["document_type"] == "permiso_inac_adjunto"
    result = await patch(general, op, payload={"inac_permit": True})
    assert result.status_code == 200, result.text
    assert result.json()["payload"]["inac_permit"] is True


async def test_pilot_can_complete_airports_only(pilot):
    path = f"{API}/catalog-items/"
    created = await pilot.post(
        path,
        json={
            "catalog": "airports",
            "code": "SVZZ",
            "name": "Prueba local",
            "extra": "domestic",
            "runway_length_m": 1500,
        },
    )
    assert created.status_code == 201, created.text
    item = created.json()
    changed = await pilot.patch(f"{path}{item['id']}/", json={"runway_length_m": 1600})
    assert changed.status_code == 200, changed.text
    assert changed.json()["runway_length_m"] == 1600
    forbidden = await pilot.post(
        path, json={"catalog": "fuel_suppliers", "code": "test-denied", "name": "Prueba"}
    )
    assert forbidden.status_code == 403, forbidden.text
    assert (await pilot.delete(f"{path}{item['id']}/")).status_code == 403


async def test_ground_fuel_and_preflight_approval_then_postflight_report(
    pilot, ground, maintenance
):
    op = await make_operation(pilot)
    planned = await patch(pilot, op, payload={"planned_fuel": 100})
    assert planned.status_code == 200, planned.text
    ground_ticket = await ground.get(f"{API}/tickets/{op['id']}/")
    assert ground_ticket.status_code == 200, ground_ticket.text
    context = ground_ticket.json()["payload"]
    assert context["planned_fuel"] == 100 and context["fuel_quantity"] == 100
    assert context["fuel_requested"] is True and "origin" not in context
    for viewer in (ground, maintenance):
        scoped = (await viewer.get(f"{API}/tickets/{op['id']}/")).json()
        assert not {"origin", "destination", "return_airport"}.intersection(scoped["payload"])
        assert all(relation["kind"] != "airport" for relation in scoped["relations"])
        timeline = (await viewer.get(f"{API}/tickets/{op['id']}/history/?limit=100")).json()["data"]
        assert all(
            change["field"] not in {"origin", "destination", "departure_time"}
            for event in timeline
            for change in event["changes"]
        )

    assert (await decide(pilot, op, "planning")).status_code == 201
    preflight = await patch(
        pilot,
        op,
        payload={
            "crew_inspection": True,
            "preflight_findings": ["engine"],
            "preflight_detail": "Vibración de prueba",
            "preflight_ata_chapter": "72",
        },
    )
    assert preflight.status_code == 200, preflight.text
    assert (await decide(pilot, op, "preflight")).status_code == 422
    assert (await upload(pilot, op, field_key="fuel_slip_file")).status_code == 403
    assert (await decide(ground, op, "ground")).status_code == 422
    assert (await upload(ground, op, field_key="off_base_fuel_file")).status_code == 403
    await attach(ground, op, "base.pdf", field_key="fuel_slip_file")
    assert (await decide(ground, op, "ground")).status_code == 201
    off_base = await patch(pilot, op, payload={"off_base": True, "off_base_fuel_liters": 20})
    assert off_base.status_code == 200, off_base.text
    await attach(pilot, op, "foraneo.pdf", field_key="off_base_fuel_file")
    assert (await decide(pilot, op, "preflight")).status_code == 201
    assert (await decide(pilot, op, "requirements")).status_code == 422
    blocked = await patch(
        pilot, op, payload={"actual_departure": "08:00", "actual_arrival": "08:30"}
    )
    assert blocked.status_code == 422, blocked.text
    notices = await maintenance.get(f"{API}/notifications/", params={"limit": 100})
    assert any("prevuelo" in item["title"].lower() for item in notices.json()["data"])
    evaluation = await patch(
        maintenance,
        op,
        payload={"preflight_airworthy": True, "preflight_maintenance_note": "Evaluación de prueba"},
    )
    assert evaluation.status_code == 200, evaluation.text
    approved = await decide(maintenance, op, "preflight_clearance")
    assert approved.status_code == 201, approved.text
    crew_notices = await pilot.get(f"{API}/notifications/", params={"limit": 100})
    assert any(
        "Visto bueno de prevuelo registrado" in item["title"]
        for item in crew_notices.json()["data"]
    )
    recorded = await patch(
        pilot, op, payload={"actual_departure": "08:00", "actual_arrival": "08:30"}
    )
    assert recorded.status_code == 200, recorded.text
    flown = await decide(pilot, op, "requirements")
    assert flown.status_code == 201, flown.text
    report = (await technical_reports(pilot, op))[0]
    saved = await patch(
        pilot,
        report,
        payload={"has_finding": True, "description": "Novedad de prueba", "ata_chapter": "72"},
    )
    assert saved.status_code == 200, saved.text
    assert (await decide(pilot, report, "report")).status_code == 201
    viewed = await maintenance.get(f"{API}/tickets/{report['id']}/")
    assert viewed.json()["payload"]["description"] == "Novedad de prueba"
    assert viewed.json()["payload"]["ata_chapter"] == "72"
    notices = await maintenance.get(f"{API}/notifications/", params={"limit": 100})
    assert any(
        "Novedad de la aeronave después del vuelo" in item["title"]
        for item in notices.json()["data"]
    )
    assert (await decide(maintenance, report, "diagnosis")).status_code == 201


@pytest.mark.parametrize("payment_method", ["mobile", "cash", "transfer", "card", "other"])
async def test_payment_receipt_required(pilot, logged, payment_method):
    administration, _ = await logged("admin@transvalor.com")
    op = await make_operation(pilot)
    expense = await make_expense(administration, op, payment_method=payment_method)
    await attach(administration, expense, "factura.pdf", field_key="support")
    refused = await decide(administration, expense, "verify")
    assert refused.status_code == 422, refused.text
    assert (await upload(pilot, expense, field_key="payment_proof")).status_code == 404
    await attach(administration, expense, "pago.pdf", field_key="payment_proof")
    verified = await decide(administration, expense, "verify")
    assert verified.status_code == 201, verified.text


@pytest.mark.parametrize("method", [None, ""])
async def test_payment_method_required_only_when_verifying(pilot, logged, method):
    administration, _ = await logged("admin@transvalor.com")
    op = await make_operation(pilot)
    expense = await make_expense(
        administration, op, **({"payment_method": method} if method is not None else {})
    )
    await attach(administration, expense, "factura.pdf", field_key="support")
    for result in (
        await decide(administration, expense, "verify"),
        await patch(administration, expense, status_code="verified"),
    ):
        assert result.status_code == 422 and "medio de pago" in result.json()["detail"]
    await attach(administration, expense, "recibido.png", field_key="payment_proof")
    result = await patch(
        administration, expense, payload={"payment_method": "cash"}, status_code="verified"
    )
    assert result.status_code == 200 and result.json()["status_code"] == "verified", result.text
    proof = next(file for file in result.json()["files"] if file["document_type"] == "pago_gasto")
    assert proof.get("extraction") is None


async def test_internal_towing_and_rejection_do_not_require_payment(pilot, logged):
    administration, _ = await logged("admin@transvalor.com")
    op = await make_operation(pilot)
    towing = await make_expense(administration, op, concept="towing")
    result = await decide(administration, towing, "verify")
    assert result.status_code == 201 and result.json()["status_code"] == "verified", result.text
    expense = await make_expense(administration, op)
    result = await decide(administration, expense, "verify", "rejected")
    assert result.status_code == 201 and result.json()["status_code"] == "rejected", result.text


async def test_authorization_and_invoice_review_precede_payment(pilot, logged, director):
    administration, _ = await logged("admin@transvalor.com")
    op = await make_operation(pilot)
    expense = await make_expense(administration, op, amount=800)
    receipt = await read_receipt(administration, expense)
    response = await decide(administration, expense, "verify")
    assert response.status_code == 422 and "autorizaci" in response.json()["detail"]
    assert (await director.post(ticket_url(expense, "authorize/"), json={})).status_code == 200
    response = await decide(administration, expense, "verify")
    assert response.status_code == 422 and "lectura" in response.json()["detail"]
    pinned = {
        "amount": 800,
        "currency": "USD",
        "expense_date": expense["accounting_date"],
        "concept": "fuel",
    }
    fields = [
        {"key": field["key"], "value": pinned.get(field["key"], field["value"])}
        for field in receipt["extraction"]["fields"]
    ]
    validated = await administration.post(
        ticket_url(expense, f"attachments/{receipt['id']}/validate/"),
        json={"fields": fields, "confirmed": [field["key"] for field in fields]},
    )
    assert validated.status_code == 200, validated.text
    response = await decide(administration, expense, "verify")
    assert response.status_code == 422 and "medio de pago" in response.json()["detail"]
    await record_payment(administration, expense)
    response = await decide(administration, expense, "verify")
    assert (
        response.status_code == 201 and response.json()["status_code"] == "verified"
    ), response.text


async def test_return_and_alternates_survive_pilot_route_edits(pilot):
    op = await make_operation(
        pilot,
        service_condition=["round_trip", "stopover"],
        origin="SVMI",
        destination="PZO",
        return_origin="PZO",
        return_destination="SVMI",
    )
    changed = await patch(
        pilot,
        op,
        payload={
            "return_airport": "SVCS",
            "return_destination": "SVCS",
            "stops": "SVAN @alternateAirport=SVMI",
            "leg_alternates": "SVMI @leg=destination\nSVAN @leg=return_destination",
        },
    )
    assert changed.status_code == 200, changed.text
    saved = changed.json()["payload"]
    assert saved["return_airport"] == "SVCS" and saved["return_destination"] == "SVCS"
    assert "@alternateAirport=SVMI" in saved["stops"]
    assert "@leg=return_destination" in saved["leg_alternates"]
    denied = await patch(pilot, op, payload={"stops": "SVAN @alternateAirport=SVAN"})
    assert denied.status_code == 422, denied.text


async def test_off_base_only_fuel_does_not_wait_for_ground(pilot, ground):
    op = await make_operation(pilot)
    planned = await patch(pilot, op, payload={"planned_fuel": 80, "off_base": True})
    assert planned.status_code == 200, planned.text
    context = (await ground.get(f"{API}/tickets/{op['id']}/")).json()["payload"]
    assert context["off_base"] is True and context["fuel_requested"] is False
    assert (await decide(pilot, op, "planning")).status_code == 201
    updated = await patch(
        pilot,
        op,
        payload={"crew_inspection": True, "preflight_findings": [], "off_base_fuel_liters": 80},
    )
    assert updated.status_code == 200, updated.text
    assert (await decide(pilot, op, "preflight")).status_code == 422
    await attach(pilot, op, "foraneo.pdf", field_key="off_base_fuel_file")
    result = await decide(pilot, op, "preflight")
    assert result.status_code == 201, result.text


async def test_multiple_foreign_fuel_receipts_have_individual_quantities(pilot, ground):
    import json

    op = await make_operation(pilot)
    assert (
        await patch(pilot, op, payload={"off_base": True, "planned_fuel": 100})
    ).status_code == 200
    assert (await decide(pilot, op, "planning")).status_code == 201
    assert (await upload(ground, op, field_key="off_base_fuel_file")).status_code == 403
    first = (await attach(pilot, op, "foraneo-1.pdf", field_key="off_base_fuel_file"))["files"][-1]
    second = (await attach(pilot, op, "foraneo-2.pdf", field_key="off_base_fuel_file"))["files"][-1]
    entries = [{"file_id": first["id"], "liters": 40.5}, {"file_id": second["id"], "liters": 60}]
    assert (
        await patch(pilot, op, payload={"off_base_fuel_liters": 100.5, "crew_inspection": True})
    ).status_code == 200
    assert (await decide(pilot, op, "preflight")).status_code == 422
    for invalid in [
        entries[:1],
        [entries[0], entries[0]],
        [entries[0], {**entries[1], "liters": 0}],
        [entries[0], {**entries[1], "file_id": "invalid"}],
    ]:
        refused = await patch(pilot, op, payload={"off_base_fuel_entries": json.dumps(invalid)})
        assert refused.status_code == 422, refused.text
    result = await patch(pilot, op, payload={"off_base_fuel_entries": json.dumps(entries)})
    assert result.status_code == 200, result.text
    assert result.json()["payload"]["off_base_fuel_liters"] == 100.5
    assert (await decide(pilot, op, "preflight")).status_code == 201
    third = (await attach(pilot, op, "foraneo-3.pdf", field_key="off_base_fuel_file"))["files"][-1]
    assert (await decide(pilot, op, "preflight")).status_code == 422
    entries.append({"file_id": third["id"], "liters": 15.25})
    result = await patch(pilot, op, payload={"off_base_fuel_entries": json.dumps(entries)})
    assert result.status_code == 200, result.text
    stored = (await pilot.get(f"{API}/tickets/{op['id']}/")).json()["payload"]
    assert stored["off_base_fuel_liters"] == 115.75
    assert json.loads(stored["off_base_fuel_entries"]) == entries


async def test_flight_requires_recorded_preflight_even_without_findings(pilot, ground):
    op = await make_operation(pilot)
    assert (await patch(pilot, op, payload={"planned_fuel": 50})).status_code == 200
    assert (await decide(pilot, op, "planning")).status_code == 201
    assert (
        await patch(pilot, op, payload={"crew_inspection": True, "preflight_findings": []})
    ).status_code == 200
    assert (await decide(pilot, op, "preflight")).status_code == 422
    assert (await patch(pilot, op, payload={"actual_arrival": "08:30"})).status_code == 422
    report = (await technical_reports(pilot, op))[0]
    assert (await patch(pilot, report, payload={"actual_arrival": "08:30"})).status_code == 422
    assert (await decide(pilot, op, "requirements")).status_code == 422
    evidence = (await attach(ground, op, "base.pdf", field_key="fuel_slip_file"))["files"][-1]
    assert (await decide(ground, op, "ground")).status_code == 201
    assert (
        await ground.delete(f"{API}/tickets/{op['id']}/attachments/{evidence['id']}/")
    ).status_code == 200
    assert (await decide(pilot, op, "preflight")).status_code == 422
    await attach(ground, op, "base-corregido.pdf", field_key="fuel_slip_file")
    assert (await decide(pilot, op, "preflight")).status_code == 201
    assert (
        await patch(pilot, op, payload={"actual_departure": "08:00", "actual_arrival": "08:30"})
    ).status_code == 200
    assert (await decide(pilot, op, "requirements")).status_code == 201


async def test_copilot_can_register_foreign_fuel(admin, logged, uniq, pilot):
    email = f"{uniq('copiloto')}@example.com"
    user = await create_user(admin, email, await role_id(admin, "copilot"), aircraft_id="YV2323")
    password = await activate(admin, user["id"])
    copilot, _ = await logged(email, password)
    op = await make_operation(pilot)
    updated = await patch(copilot, op, payload={"planned_fuel": 80, "off_base": True})
    assert updated.status_code == 200, updated.text
    assert (await decide(copilot, op, "planning")).status_code == 201
    preflight = await patch(
        copilot,
        op,
        payload={
            "crew_inspection": True,
            "preflight_findings": [],
            "off_base_fuel_liters": 80,
        },
    )
    assert preflight.status_code == 200, preflight.text
    assert (await upload(copilot, op, field_key="fuel_slip_file")).status_code == 403
    await attach(copilot, op, "foraneo.pdf", field_key="off_base_fuel_file")
    assert (await decide(copilot, op, "preflight")).status_code == 201
