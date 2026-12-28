"""Crew planning, actual arrival, manifest certification and operation receipts."""

from tests.e2e.attachments_support import attach, upload
from tests.e2e.closing_support import closing, decide, record_preflight, technical_reports
from tests.e2e.test_passengers import manifest, person, put
from tests.e2e.tickets_support import make_expense, make_operation, patch


async def test_ground_reads_planning_but_only_crew_can_register_it(pilot, ground):
    op = await make_operation(pilot)
    changed = await patch(pilot, op, payload={"planned_fuel": 450, "crew_inspection": True})
    assert changed.status_code == 200, changed.text
    denied = await patch(ground, op, payload={"planned_fuel": 900})
    assert denied.status_code == 403, denied.text
    assert (await decide(ground, op, "planning")).status_code == 403
    assert (await decide(pilot, op, "planning")).status_code == 201


async def test_management_adds_rav91_people_and_crew_certifies_after_landing(general, pilot):
    op = await make_operation(general)
    assert op["payload"]["regime"] == "rav_91"
    first, second = person("Primera persona"), person("Segunda persona")
    saved = await put(general, op, [first])
    assert saved.status_code == 200, saved.text
    assert saved.json()[0]["traveled"] is None
    saved = await put(general, op, [first, second])
    assert saved.status_code == 200, saved.text
    assert (await decide(pilot, op, "requirements")).status_code == 422
    await record_preflight(pilot, op)
    arrived = await patch(pilot, op, payload={"actual_arrival": "11:30"})
    assert arrived.status_code == 200, arrived.text
    assert (await put(general, op, [first, second, person()])).status_code == 409
    assert (await decide(pilot, op, "requirements")).status_code == 422
    marks = await put(pilot, op, [{**first, "traveled": True}, {**second, "traveled": False}])
    assert marks.status_code == 200, marks.text
    assert [row["traveled"] for row in await manifest(general, op)] == [True, False]
    result = await decide(pilot, op, "requirements")
    assert result.status_code == 201, result.text


async def test_arrival_can_be_confirmed_on_the_linked_report(pilot):
    op = await make_operation(pilot)
    report = (await technical_reports(pilot, op))[0]
    assert (await decide(pilot, report, "report")).status_code == 422
    await record_preflight(pilot, op)
    result = await patch(pilot, report, payload={"actual_arrival": "12:00"})
    assert result.status_code == 200, result.text
    result = await decide(pilot, report, "report")
    assert result.status_code == 201, result.text
    result = await decide(pilot, op, "requirements")
    assert result.status_code == 201, result.text


async def test_operation_receipts_have_specific_owner_and_document_type(pilot, ground, general):
    op = await make_operation(pilot)
    types = {
        "dosa_payment_file": "pago_dosa",
        "per_diem_invoice": "factura_viaticos",
    }
    for key, document_type in types.items():
        denied = await upload(ground, op, field_key=key)
        assert denied.status_code == 403, denied.text
        file = await attach(pilot, op, field_key=key)
        assert file["files"][-1]["document_type"] == document_type
    assert (await upload(pilot, op, field_key="fuel_slip_file")).status_code == 403
    fuel = await attach(ground, op, field_key="fuel_slip_file")
    assert fuel["files"][-1]["document_type"] == "soporte_combustible"
    denied = await pilot.delete(
        f"/api/v1/tickets/{op['id']}/attachments/{fuel['files'][-1]['id']}/"
    )
    assert denied.status_code == 403
    invoice = await attach(ground, op, field_key="cost_invoice")
    assert invoice["files"][-1]["document_type"] == "factura_suministros"
    fbo = await patch(
        general, op, payload={"fbo_processed": True, "fbo_name": "caracas_flight_service"}
    )
    assert fbo.status_code == 200, fbo.text
    assert (await upload(ground, op, field_key="cost_invoice")).status_code == 422


async def test_person_documents_without_a_client_are_linked_to_the_manifest(
    general, pilot, ground, maintenance
):
    op = await make_operation(general)
    passenger = person("Persona sin cliente")
    result = await put(general, op, [passenger])
    assert result.status_code == 200, result.text
    uploaded = await attach(general, op, field_key="passenger_document")
    evidence = uploaded["files"][-1]
    assert evidence["document_type"] == "documento_pasajero"
    for viewer in (ground, maintenance):
        scoped = await viewer.get(f"/api/v1/tickets/{op['id']}/")
        assert scoped.status_code == 200 and evidence["id"] not in {
            file["id"] for file in scoped.json()["files"]
        }
        listed = await viewer.get(f"/api/v1/tickets/{op['id']}/attachments/")
        assert listed.status_code == 200 and evidence["id"] not in {
            file["id"] for file in listed.json()
        }
        assert (
            await viewer.get(f"/api/v1/tickets/{op['id']}/attachments/{evidence['id']}/download/")
        ).status_code == 404
    passenger["documents"] = [
        {"kind": "cedula", "number": passenger["document"], "attachment_id": evidence["id"]}
    ]
    linked = await put(general, op, [passenger])
    assert linked.status_code == 200, linked.text
    assert (await manifest(pilot, op))[0]["documents"][0]["attachment_id"] == evidence["id"]
    other = await make_operation(general)
    refused = await put(general, other, [passenger])
    assert refused.status_code == 422, refused.text


async def test_towing_expenses_do_not_require_receipts(ground):
    op = await make_operation(ground)
    expense = await make_expense(ground, op, concept="towing")
    assert not any(hit["action"] == "require_support" for hit in expense["rule_hits"])
    summary = await closing(ground, op)
    assert not any(
        blocker["ticket_id"] == expense["id"] and blocker["kind"] == "expense_without_support"
        for blocker in summary["blockers"]
    )


async def test_crew_registers_actual_dated_route_including_next_day_without_reentering_clocks(
    pilot,
):
    from datetime import date, timedelta
    from tests.e2e.tickets_support import FUTURE_DAY

    tomorrow = (date.fromisoformat(FUTURE_DAY) + timedelta(days=1)).isoformat()
    op = await make_operation(
        pilot,
        service_condition=["round_trip"],
        departure_time="23:00",
        destination_date=tomorrow,
        destination_time="00:00",
        return_date=tomorrow,
        return_time="22:00",
        return_arrival_date=tomorrow,
        return_arrival_time="23:00",
        return_destination="SVMI",
    )
    await record_preflight(pilot, op)
    checked = await patch(
        pilot,
        op,
        payload={"actual_departure": "23:00", "actual_arrival": "23:00", "arrival_next_day": True},
    )
    assert checked.status_code == 200, checked.text
    payload = checked.json()["payload"]
    assert payload["operated_minutes"] == 120 and payload["actt"] == "2.0"
    assert payload["arrival_next_day"] is True
    result = await decide(pilot, op, "requirements")
    assert result.status_code == 201, result.text


async def test_report_without_findings_reuses_flight_confirmation(pilot):
    op = await make_operation(pilot)
    report = (await technical_reports(pilot, op))[0]
    await record_preflight(pilot, op)
    flight = await patch(pilot, op, payload={"actual_arrival": "11:30"})
    assert flight.status_code == 200, flight.text
    saved = await patch(pilot, report, payload={"has_finding": False})
    assert saved.status_code == 200, saved.text
    assert saved.json()["payload"]["description"] == "Sin novedad"
    assert "actual_arrival" not in saved.json()["payload"]
    decided = await decide(pilot, report, "report")
    assert decided.status_code == 201, decided.text
    assert decided.json()["status_code"] == "no_findings"


async def test_report_with_a_finding_requires_real_description(pilot):
    op = await make_operation(pilot)
    report = (await technical_reports(pilot, op))[0]
    await record_preflight(pilot, op)
    flight = await patch(pilot, op, payload={"actual_arrival": "11:30"})
    assert flight.status_code == 200, flight.text
    saved = await patch(pilot, report, payload={"has_finding": True})
    assert saved.status_code == 200, saved.text
    rejected = await decide(pilot, report, "report")
    assert rejected.status_code == 422, rejected.text
    saved = await patch(pilot, report, payload={"description": "Vibración en el motor izquierdo"})
    assert saved.status_code == 200, saved.text
    decided = await decide(pilot, report, "report")
    assert decided.status_code == 201, decided.text
    assert decided.json()["status_code"] == "in_review"


async def test_administration_associates_the_receipt_uploaded_by_the_pilot(pilot, logged):
    administration, _ = await logged("admin@transvalor.com")
    op = await make_operation(pilot)
    changed = await patch(pilot, op, payload={"dosa_noted": True})
    assert changed.status_code == 200, changed.text
    uploaded = await attach(pilot, op, "dosa.pdf", field_key="dosa_payment_file")
    receipt = uploaded["files"][-1]
    financial = {"missing_expense", "unassigned_receipt"}
    assert not financial.intersection(b["kind"] for b in (await closing(pilot, op))["blockers"])
    assert financial <= {b["kind"] for b in (await closing(administration, op))["blockers"]}

    expense = await make_expense(administration, op, concept="dosa")
    url = f"/api/v1/tickets/{expense['id']}/attachments/from-operation/"
    assert (await pilot.post(url, json={"file_id": receipt["id"]})).status_code == 403
    linked = await administration.post(url, json={"file_id": receipt["id"]})
    assert linked.status_code == 200, linked.text
    assert linked.json()["files"][0]["storage"]["document_id"] == receipt["storage"]["document_id"]
    assert not financial.intersection(
        b["kind"] for b in (await closing(administration, op))["blockers"]
    )
