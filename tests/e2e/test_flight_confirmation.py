"""Crew planning, actual arrival, manifest certification and operation receipts."""

from tests.e2e.attachments_support import attach, upload
from tests.e2e.closing_support import closing, decide, technical_reports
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
    result = await patch(pilot, report, payload={"actual_arrival": "12:00"})
    assert result.status_code == 200, result.text
    result = await decide(pilot, report, "report")
    assert result.status_code == 201, result.text
    result = await decide(pilot, op, "requirements")
    assert result.status_code == 201, result.text


async def test_operation_receipts_have_specific_owner_and_document_type(pilot, ground):
    op = await make_operation(pilot)
    types = {
        "dosa_payment_file": "pago_dosa",
        "fuel_slip_file": "soporte_combustible",
        "per_diem_invoice": "factura_viaticos",
    }
    for key, document_type in types.items():
        denied = await upload(ground, op, field_key=key)
        assert denied.status_code == 403, denied.text
        file = await attach(pilot, op, field_key=key)
        assert file["files"][-1]["document_type"] == document_type
    invoice = await attach(ground, op, field_key="cost_invoice")
    assert invoice["files"][-1]["document_type"] == "factura_suministros"
    fbo = await patch(
        pilot, op, payload={"fbo_processed": True, "fbo_name": "caracas_flight_service"}
    )
    assert fbo.status_code == 200, fbo.text
    assert (await upload(ground, op, field_key="cost_invoice")).status_code == 422


async def test_person_documents_without_a_client_are_linked_to_the_manifest(general, pilot):
    op = await make_operation(general)
    passenger = person("Persona sin cliente")
    result = await put(general, op, [passenger])
    assert result.status_code == 200, result.text
    uploaded = await attach(general, op, field_key="passenger_document")
    evidence = uploaded["files"][-1]
    assert evidence["document_type"] == "documento_pasajero"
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
