"""A preflight notice identifies the actual findings and maintenance decision."""

from tests.e2e.closing_support import decide
from tests.e2e.conftest import API
from tests.e2e.tickets_support import make_operation, patch


async def test_preflight_specific_notices_and_rejection_keep_flight_blocked(pilot, maintenance):
    op = await make_operation(pilot)
    assert (await decide(pilot, op, "planning")).status_code == 201
    assert (
        await patch(
            pilot,
            op,
            payload={
                "crew_inspection": True,
                "preflight_findings": ["engine", "electrical"],
                "preflight_detail": "Vibración e indicador intermitente",
                "preflight_ata_chapter": "72",
            },
        )
    ).status_code == 200
    assert (
        await patch(maintenance, op, payload={"preflight_maintenance_note": "Inspección pendiente"})
    ).status_code == 200
    assert (await decide(maintenance, op, "preflight_clearance", "rejected")).status_code == 422
    assert (await decide(pilot, op, "preflight")).status_code == 201
    assert (await decide(pilot, op, "preflight_clearance")).status_code == 403

    async def notices(actor):
        result = await actor.get(
            f"{API}/notifications/", params={"ticket_id": op["id"], "limit": 100}
        )
        assert result.status_code == 200, result.text
        return result.json()["data"]

    incoming = next(
        item for item in await notices(maintenance) if "Novedades de prevuelo" in item["title"]
    )
    for detail in (
        op["code"],
        "YV2323",
        "Motor o hélices",
        "Instrumentos o sistema eléctrico",
        "72",
        "Vibración e indicador intermitente",
    ):
        assert detail in incoming["body"]

    assert (
        await patch(
            maintenance,
            op,
            payload={
                "preflight_airworthy": False,
                "preflight_maintenance_note": "Revisar el motor",
            },
        )
    ).status_code == 200
    assert (await decide(maintenance, op, "preflight_clearance", "rejected")).status_code == 201
    refused = next(
        item for item in await notices(pilot) if "Vuelo sin autorización" in item["title"]
    )
    assert "Revisar el motor" in refused["body"] and "Motor o hélices" in refused["body"]
    assert (
        await patch(pilot, op, payload={"actual_departure": "08:00", "actual_arrival": "08:30"})
    ).status_code == 422
    assert (await decide(pilot, op, "requirements")).status_code == 422

    assert (
        await patch(
            maintenance,
            op,
            payload={
                "preflight_airworthy": True,
                "preflight_maintenance_note": "Evaluación completada",
            },
        )
    ).status_code == 200
    assert (await decide(maintenance, op, "preflight_clearance")).status_code == 201
    granted = next(
        item
        for item in await notices(pilot)
        if "Visto bueno de prevuelo registrado" in item["title"]
    )
    assert "Evaluación completada" in granted["body"] and "Motor o hélices" in granted["body"]

    # An approval applies only to the findings that were evaluated.
    assert (
        await patch(pilot, op, payload={"preflight_detail": "Novedad adicional"})
    ).status_code == 200
    assert (
        await patch(pilot, op, payload={"actual_departure": "08:00", "actual_arrival": "08:30"})
    ).status_code == 422
    assert (await decide(pilot, op, "preflight")).status_code == 201
    assert (await decide(pilot, op, "requirements")).status_code == 422
    assert (
        await patch(
            maintenance,
            op,
            payload={"preflight_airworthy": True, "preflight_maintenance_note": "Nueva evaluación"},
        )
    ).status_code == 200
    assert (await decide(maintenance, op, "preflight_clearance")).status_code == 201
    assert (
        await patch(pilot, op, payload={"actual_departure": "08:00", "actual_arrival": "08:30"})
    ).status_code == 200
    assert (await decide(pilot, op, "requirements")).status_code == 201
