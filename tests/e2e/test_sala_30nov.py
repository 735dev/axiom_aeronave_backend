"""30 Nov 2026 room: manifest, double booking, runway, INAC permit."""

from __future__ import annotations

import uuid

from tests.e2e.conftest import API
from tests.e2e.tickets_support import TICKETS, make_operation

ITEMS = f"{API}/catalog-items/"


def _operation(**payload):
    body = {
        "date": "2026-12-20",
        "origin": "SVMI",
        "destination": "PZO",
        "aircraft": "YV2323",
        "departure_time": "08:00",
    }
    body.update(payload)
    return {"type_code": "operation", "title": "Sala 30 nov", "payload": body}


class TestManifest:
    async def test_operations_sees_the_name_and_general_management_does_not(self, ops, general):
        op = await make_operation(ops, title="Manifiesto")
        saved = await ops.request(
            "PUT",
            f"{TICKETS}{op['id']}/passengers/",
            json={
                "passengers": [
                    {
                        "full_name": "Ana Pérez",
                        "document": "V12345678",
                        "nationality": "VE",
                        "birth_date": "1990-01-01",
                    }
                ]
            },
        )
        assert saved.status_code == 200, saved.text
        hidden = await general.get(f"{TICKETS}{op['id']}/passengers/")
        assert hidden.status_code == 403
        assert "manifiesto" in hidden.text.lower() or "personal" in hidden.text.lower()

    async def test_the_pilot_and_administration_see_it(self, ops, pilot, accounting):
        op = await make_operation(ops, title="Manifiesto tripulación")
        await ops.request(
            "PUT",
            f"{TICKETS}{op['id']}/passengers/",
            json={
                "passengers": [
                    {
                        "full_name": "Ana Pérez",
                        "document": "V22345678",
                        "nationality": "VE",
                        "birth_date": "1990-01-01",
                    }
                ]
            },
        )
        assert (await pilot.get(f"{TICKETS}{op['id']}/passengers/")).status_code == 200
        assert (await accounting.get(f"{TICKETS}{op['id']}/passengers/")).status_code == 200


class TestReservation:
    async def test_the_same_tail_day_and_hour_is_rejected_and_another_hour_is_not(self, general):
        first = await general.post(TICKETS, json=_operation(departure_time="11:15"))
        assert first.status_code == 201, first.text
        again = await general.post(TICKETS, json=_operation(departure_time="11:15"))
        assert again.status_code == 422
        assert "11:15" in again.text
        other = await general.post(TICKETS, json=_operation(departure_time="11:45"))
        assert other.status_code == 201, other.text


class TestRunway:
    async def test_the_king_cannot_leave_paramillo_and_the_cheyenne_can(self, general):
        king = await general.post(
            TICKETS,
            json=_operation(
                aircraft="YV2822",
                origin="SVPM",
                destination="SVMI",
                date="2026-12-21",
                departure_time="07:00",
            ),
        )
        assert king.status_code == 422
        assert "Paramillo" in king.text
        other = await general.post(
            TICKETS,
            json=_operation(
                aircraft="YV3143",
                origin="SVPM",
                destination="SVMI",
                date="2026-12-21",
                departure_time="07:10",
            ),
        )
        assert other.status_code == 201, other.text


class TestInac:
    async def test_an_uncontrolled_airport_asks_for_the_permit(self, admin, general):
        code = f"SV{uuid.uuid4().hex[:4].upper()}"
        created = await admin.post(
            ITEMS,
            json={
                "catalog": "airports",
                "code": code,
                "name": "Pista sin torre",
                "extra": "domestic",
                "control": "uncontrolled",
            },
        )
        assert created.status_code == 201, created.text
        missing = await general.post(
            TICKETS,
            json=_operation(
                origin=code,
                destination="SVMI",
                date="2026-12-22",
                departure_time="06:00",
            ),
        )
        assert missing.status_code == 422
        assert "INAC" in missing.text
        allowed = await general.post(
            TICKETS,
            json=_operation(
                origin=code,
                destination="SVMI",
                date="2026-12-22",
                departure_time="06:20",
                inac_permit=True,
                inac_permit_number="INAC-24",
            ),
        )
        assert allowed.status_code == 201, allowed.text
