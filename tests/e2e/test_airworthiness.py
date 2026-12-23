"""Maintenance holds must apply to the fleet, future flights and confirmation."""

import json

import pytest

from tests.e2e.closing_support import decide, record_preflight
from tests.e2e.conftest import API
from tests.e2e.tickets_support import OPERATION, TICKETS, get_ticket, make_operation, patch

ITEMS = f"{API}/catalog-items/"
CALENDAR = f"{API}/calendar/"


@pytest.fixture
async def fleet(admin, uniq):
    tail = uniq("YV").upper()
    r = await admin.post(
        ITEMS,
        json={
            "catalog": "aircrafts",
            "code": tail,
            "name": "Prueba local",
            "extra": "king_air_200",
        },
    )
    assert r.status_code == 201, r.text
    aircraft = r.json()
    r = await admin.post(
        ITEMS,
        json={
            "catalog": "aircraft_sheets",
            "code": tail,
            "name": tail,
            "extra": json.dumps({"status": "operational", "regime": "rav_91"}),
        },
    )
    assert r.status_code == 201, r.text
    return aircraft, r.json()


def item_url(item):
    return f"{ITEMS}{item['id']}/"


async def new_flight(general, tail, time="14:00", **extra):
    return await general.post(
        TICKETS,
        json={
            "type_code": "operation",
            "payload": {**OPERATION, "aircraft": tail, "departure_time": time, **extra},
        },
    )


async def test_calendar_holds_existing_flights_and_only_releases_when_all_are_removed(
    fleet, maintenance, general, pilot, admin
):
    aircraft, _ = fleet
    tail = aircraft["code"]
    op = await make_operation(general, aircraft=tail, departure_time="09:00")
    await record_preflight(pilot, op)
    day = OPERATION["date"]
    body = {
        "title": "Motor",
        "aircraft_code": tail,
        "blocks_aircraft": True,
        "starts_at": f"{day}T08:00:00-04:00",
        "ends_at": f"{day}T18:00:00-04:00",
    }
    first = await maintenance.post(CALENDAR, json=body)
    assert first.status_code == 201, first.text
    assert (await get_ticket(general, op))["status_code"] == "flight_blocked"
    events = (
        await maintenance.get(
            CALENDAR, params={"start": f"{day}T00:00:00-04:00", "end": f"{day}T23:59:59-04:00"}
        )
    ).json()
    assert (
        next(event for event in events if event["ticket_id"] == op["id"])["ticket_status_code"]
        == "flight_blocked"
    )
    blocked = await new_flight(general, tail)
    assert blocked.status_code == 422 and "Motor" in blocked.json()["detail"]
    assert (
        await patch(pilot, op, payload={"actual_departure": "09:00", "actual_arrival": "09:30"})
    ).status_code == 422
    assert (await decide(pilot, op, "requirements")).status_code == 422
    assert (await patch(admin, op, status_code="planned")).status_code == 422
    second = await maintenance.post(CALENDAR, json={**body, "title": "Eléctrico"})
    assert second.status_code == 201, second.text
    assert (await maintenance.delete(f"{CALENDAR}{first.json()['id']}/")).status_code == 204
    assert (await get_ticket(general, op))["status_code"] == "flight_blocked"
    assert (
        await maintenance.patch(
            f"{CALENDAR}{second.json()['id']}/", json={"blocks_aircraft": False}
        )
    ).status_code == 200
    assert (await get_ticket(general, op))["status_code"] == "planned"
    assert (
        await patch(pilot, op, payload={"actual_departure": "09:00", "actual_arrival": "09:30"})
    ).status_code == 200


async def test_maintenance_can_change_only_fleet_condition_or_activation(
    fleet, maintenance, general, pilot
):
    aircraft, sheet = fleet
    tail = aircraft["code"]
    op = await make_operation(general, aircraft=tail, departure_time="09:00")
    assert (
        await maintenance.patch(item_url(aircraft), json={"name": "Otra marca"})
    ).status_code == 403
    assert (await pilot.patch(item_url(aircraft), json={"is_active": False})).status_code == 403
    assert (
        await maintenance.patch(item_url(aircraft), json={"is_active": False})
    ).status_code == 200
    assert (await new_flight(general, tail)).status_code == 422
    assert (await get_ticket(general, op))["status_code"] == "flight_blocked"
    assert (
        await maintenance.patch(item_url(aircraft), json={"is_active": True})
    ).status_code == 200
    assert (await get_ticket(general, op))["status_code"] == "planned"
    data = json.loads(sheet["extra"])
    assert (
        await maintenance.patch(
            item_url(sheet), json={"extra": json.dumps({**data, "regime": "rav_135"})}
        )
    ).status_code == 403
    for condition in ("grounded", "maintenance"):
        changed = await maintenance.patch(
            item_url(sheet), json={"extra": json.dumps({**data, "status": condition})}
        )
        assert changed.status_code == 200, changed.text
        assert (await new_flight(general, tail)).status_code == 422
        assert (await get_ticket(general, op))["status_code"] == "flight_blocked"
    assert (
        await maintenance.patch(item_url(sheet), json={"extra": json.dumps(data)})
    ).status_code == 200
    assert (await get_ticket(general, op))["status_code"] == "planned"
    assert (await new_flight(general, tail)).status_code == 201


async def test_grounded_report_updates_fleet_future_flights_and_requires_resolution(
    fleet, maintenance, general, pilot, admin
):
    aircraft, sheet = fleet
    tail = aircraft["code"]
    flown = await make_operation(general, aircraft=tail, departure_time="08:00")
    future = await make_operation(general, aircraft=tail, departure_time="10:00")
    await record_preflight(pilot, flown)
    assert (
        await patch(pilot, flown, payload={"actual_departure": "08:00", "actual_arrival": "08:30"})
    ).status_code == 200
    assert (await decide(pilot, flown, "requirements")).status_code == 201
    children = (
        await pilot.get(TICKETS, params={"parent_id": flown["id"], "type_code": "technical_report"})
    ).json()["data"]
    report = children[0]
    assert (
        await patch(
            pilot,
            report,
            payload={"has_finding": True, "description": "Vibración de motor", "ata_chapter": "72"},
        )
    ).status_code == 200
    assert (await decide(pilot, report, "report")).status_code == 201
    assert (
        await patch(
            maintenance, report, payload={"requires_workshop": True, "aircraft_status": "grounded"}
        )
    ).status_code == 200
    result = await decide(maintenance, report, "diagnosis")
    assert result.status_code == 201 and result.json()["status_code"] == "grounded", result.text
    assert json.loads((await admin.get(item_url(sheet))).json()["extra"])["status"] == "grounded"
    assert (await get_ticket(general, future))["status_code"] == "flight_blocked"
    assert (await get_ticket(general, flown))["status_code"] == "in_progress"
    assert (await new_flight(general, tail)).status_code == 422
    assert (
        await maintenance.patch(item_url(sheet), json={"extra": sheet["extra"]})
    ).status_code == 422
    # An unperformed operation can be cancelled without fabricating a flight or a report.
    assert (await patch(admin, future, status_code="cancelled")).status_code == 200
    child_tickets = (await admin.get(TICKETS, params={"parent_id": future["id"]})).json()["data"]
    assert child_tickets and all(item["status_code"] == "cancelled" for item in child_tickets)
    # Cancelling an operation never reactivates an aircraft with a recorded fault.
    assert (await patch(admin, flown, status_code="cancelled")).status_code == 200
    assert (await new_flight(general, tail)).status_code == 422
    assert (
        await maintenance.patch(item_url(sheet), json={"extra": sheet["extra"]})
    ).status_code == 200
    assert (await new_flight(general, tail)).status_code == 201


async def test_preflight_refusal_visible_and_sent_to_general(fleet, maintenance, general, pilot):
    aircraft, _ = fleet
    op = await make_operation(general, aircraft=aircraft["code"], departure_time="09:00")
    assert (await decide(pilot, op, "planning")).status_code == 201
    assert (
        await patch(
            pilot,
            op,
            payload={
                "crew_inspection": True,
                "preflight_findings": ["engine"],
                "preflight_detail": "Vibración",
                "preflight_ata_chapter": "72",
            },
        )
    ).status_code == 200
    assert (await decide(pilot, op, "preflight")).status_code == 201
    assert (
        await patch(
            maintenance,
            op,
            payload={
                "preflight_airworthy": False,
                "preflight_maintenance_note": "Inspeccionar motor",
            },
        )
    ).status_code == 200
    assert (await decide(maintenance, op, "preflight_clearance", "rejected")).status_code == 201
    assert (await get_ticket(general, op))["status_code"] == "flight_blocked"
    notices = (await general.get(f"{API}/notifications/", params={"ticket_id": op["id"]})).json()[
        "data"
    ]
    assert any("Vuelo sin autorización de mantenimiento" == item["title"] for item in notices)
    assert (
        await patch(pilot, op, payload={"actual_departure": "09:00", "actual_arrival": "09:30"})
    ).status_code == 422
    assert (
        await patch(
            maintenance,
            op,
            payload={
                "preflight_airworthy": True,
                "preflight_maintenance_note": "Inspección completada",
            },
        )
    ).status_code == 200
    assert (await decide(maintenance, op, "preflight_clearance")).status_code == 201
    assert (await get_ticket(general, op))["status_code"] == "planned"
    assert (
        await patch(pilot, op, payload={"actual_departure": "09:00", "actual_arrival": "09:30"})
    ).status_code == 200


async def test_manual_progress_does_not_bypass_aircraft_block(
    fleet, maintenance, general, pilot, admin
):
    aircraft, _ = fleet
    op = await make_operation(general, aircraft=aircraft["code"], departure_time="09:00")
    await record_preflight(pilot, op)
    changed = await patch(admin, op, status_code="in_progress")
    assert changed.status_code == 200, changed.text
    assert (
        await maintenance.patch(item_url(aircraft), json={"is_active": False})
    ).status_code == 200
    assert (await get_ticket(general, op))["status_code"] == "flight_blocked"
    assert (
        await patch(pilot, op, payload={"actual_departure": "09:00", "actual_arrival": "09:30"})
    ).status_code == 422


async def test_workshop_requires_affirmative_airworthiness_before_return_to_service(
    fleet, maintenance, general, pilot, admin, avsec
):
    aircraft, sheet = fleet
    tail = aircraft["code"]
    flown = await make_operation(general, aircraft=tail, departure_time="08:00")
    future = await make_operation(general, aircraft=tail, departure_time="10:00")
    await record_preflight(pilot, flown)
    assert (
        await patch(pilot, flown, payload={"actual_departure": "08:00", "actual_arrival": "08:30"})
    ).status_code == 200
    assert (await decide(pilot, flown, "requirements")).status_code == 201
    report = (
        await pilot.get(TICKETS, params={"parent_id": flown["id"], "type_code": "technical_report"})
    ).json()["data"][0]
    assert (
        await patch(
            pilot,
            report,
            payload={"has_finding": True, "description": "Vibración de motor", "ata_chapter": "72"},
        )
    ).status_code == 200
    assert (await decide(pilot, report, "report")).status_code == 201
    assert (
        await patch(
            maintenance, report, payload={"requires_workshop": True, "aircraft_status": "grounded"}
        )
    ).status_code == 200
    assert (await decide(maintenance, report, "diagnosis")).status_code == 201
    for actor, step in [
        (avsec, "movement"),
        (general, "commercial"),
        (avsec, "return"),
        (maintenance, "verification"),
    ]:
        completed = await decide(actor, report, step)
        assert completed.status_code == 201, completed.text
    assert (
        await patch(maintenance, report, payload={"airworthiness_condition": "not_airworthy"})
    ).status_code == 200
    denied = await decide(maintenance, report, "airworthiness")
    assert denied.status_code == 201, denied.text
    assert denied.json()["status_code"] == "grounded"
    assert (await patch(admin, report, status_code="in_review")).status_code == 422
    assert (await patch(admin, report, status_code="solved")).status_code == 422
    assert (
        await maintenance.patch(item_url(sheet), json={"extra": sheet["extra"]})
    ).status_code == 422
    assert (await get_ticket(general, future))["status_code"] == "flight_blocked"
    assert (await new_flight(general, tail)).status_code == 422
    assert (
        await patch(maintenance, report, payload={"airworthiness_condition": "airworthy"})
    ).status_code == 200
    assert (await patch(admin, report, status_code="solved")).status_code == 422
    accepted = await decide(maintenance, report, "airworthiness")
    assert accepted.status_code == 201 and accepted.json()["status_code"] == "solved", accepted.text
    assert (await get_ticket(general, future))["status_code"] == "flight_blocked"
    assert (
        await maintenance.patch(item_url(sheet), json={"extra": sheet["extra"]})
    ).status_code == 200
    assert (await get_ticket(general, future))["status_code"] == "planned"
    assert (await new_flight(general, tail)).status_code == 201
