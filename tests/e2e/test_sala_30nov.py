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

    async def test_round_trip_allows_another_flight_after_its_return(self, general):
        day = "2027-08-16"
        first = await general.post(
            TICKETS,
            json=_operation(date=day, departure_time="09:00", destination_date=day,
                            destination_time="09:30", service_condition=["round_trip"],
                            return_date=day, return_time="16:00", return_arrival_date=day,
                            return_arrival_time="16:30", return_destination="SVMI"),
        )
        assert first.status_code == 201, first.text
        busy = await general.post(TICKETS, json=_operation(date=day, departure_time="14:38"))
        assert busy.status_code == 422, busy.text
        assert "09:00" in busy.text and "16:30" in busy.text
        free = await general.post(TICKETS, json=_operation(date=day, departure_time="16:30"))
        assert free.status_code == 201, free.text

    async def test_availability_lists_the_tail_and_a_seated_passenger(self, general, ops):
        day = "2027-08-15"
        first = await general.post(
            TICKETS,
            json=_operation(
                date=day,
                departure_time="09:00",
                destination_date=day,
                destination_time="12:00",
            ),
        )
        assert first.status_code == 201, first.text
        created = first.json()
        document = f"V{uuid.uuid4().int % 10**8:08d}"
        seated = await ops.request(
            "PUT",
            f"{TICKETS}{created['id']}/passengers/",
            json={
                "passengers": [
                    {
                        "full_name": "Ana Libre",
                        "document": document,
                        "nationality": "VE",
                        "birth_date": "1990-01-01",
                    }
                ]
            },
        )
        assert seated.status_code == 200, seated.text

        listed = await general.get(f"{TICKETS}availability/", params={"aircraft": "YV2323"})
        assert listed.status_code == 200, listed.text
        mine = [
            item
            for item in listed.json()["windows"]
            if item["code"] == created["code"] and item["kind"] == "aircraft"
        ]
        assert mine == [
            {
                "kind": "aircraft",
                "code": created["code"],
                "aircraft": "YV2323",
                "name": None,
                "document": None,
                "start": f"{day}T09:00:00",
                "end": f"{day}T12:00:00",
            }
        ]

        people = await general.get(
            f"{TICKETS}availability/",
            params={
                "aircraft": "YV3143",
                "documents": f"V-{document[1:3]}.{document[3:6]}.{document[6:]}",
            },
        )
        assert people.status_code == 200, people.text
        passenger = next(
            item
            for item in people.json()["windows"]
            if item["kind"] == "passenger" and item["code"] == created["code"]
        )
        assert passenger["aircraft"] == "YV2323"
        assert passenger["document"] == document
        assert passenger["name"] == "Ana Libre"
        assert passenger["start"] == f"{day}T09:00:00"

        hidden = await general.get(
            f"{TICKETS}availability/",
            params={"aircraft": "YV2323", "documents": document, "exclude": created["id"]},
        )
        assert hidden.status_code == 200, hidden.text
        assert all(item["code"] != created["code"] for item in hidden.json()["windows"])

        empty = await general.get(f"{TICKETS}availability/")
        assert empty.json() == {"windows": []}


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
            ),
        )
        assert allowed.status_code == 201, allowed.text
