"""28 Dec 2026: who adds suppliers, who opens hangar incidents, and people with cargo in RAV 91."""

import uuid

from tests.e2e.conftest import API
from tests.e2e.tickets_support import OPERATION, TICKETS, next_departure

ITEMS = f"{API}/catalog-items/"


def supplier() -> dict:
    return {"catalog": "suppliers", "name": f"Proveedor {uuid.uuid4().hex[:8]}"}


class TestSuppliers:
    async def test_administration_adds_and_corrects_a_supplier(self, accounting):
        created = await accounting.post(ITEMS, json=supplier())
        assert created.status_code == 201, created.text
        item = created.json()
        renamed = await accounting.patch(f"{ITEMS}{item['id']}/", json={"name": "Nombre bueno"})
        assert renamed.status_code == 200, renamed.text
        assert renamed.json()["name"] == "Nombre bueno"

    async def test_administration_cannot_touch_the_other_catalogs(self, accounting, admin):
        for catalog in ("airports", "currencies", "fuel_suppliers"):
            r = await accounting.post(ITEMS, json={"catalog": catalog, "name": "No va"})
            assert r.status_code == 403, (catalog, r.text)
        items = (await admin.get(f"{ITEMS}?catalog=currencies&limit=5")).json()["data"]
        r = await accounting.patch(f"{ITEMS}{items[0]['id']}/", json={"name": "Otro"})
        assert r.status_code == 403

    async def test_retiring_a_supplier_stays_with_the_superuser(self, accounting):
        item = (await accounting.post(ITEMS, json=supplier())).json()
        r = await accounting.patch(f"{ITEMS}{item['id']}/", json={"is_active": False})
        assert r.status_code == 403
        assert (await accounting.delete(f"{ITEMS}{item['id']}/")).status_code == 403

    async def test_the_crew_cannot_add_suppliers(self, pilot, maintenance):
        for api in (pilot, maintenance):
            assert (await api.post(ITEMS, json=supplier())).status_code == 403


class TestHangarIncident:
    BODY = {"type_code": "hangar_incident", "title": "Novedad", "payload": {"description": "Fuga"}}

    async def test_maintenance_opens_one_and_the_pilot_does_not(self, maintenance, pilot):
        r = await maintenance.post(TICKETS, json=self.BODY)
        assert r.status_code == 201, r.text
        assert (await pilot.post(TICKETS, json=self.BODY)).status_code == 403

    async def test_maintenance_corrects_it_and_others_cannot(self, maintenance, pilot, avsec):
        ticket = (await maintenance.post(TICKETS, json=self.BODY)).json()
        url = f"{TICKETS}{ticket['id']}/"
        fixed = await maintenance.patch(url, json={"payload": {"description": "Reparada"}})
        assert fixed.status_code == 200, fixed.text
        assert fixed.json()["payload"]["description"] == "Reparada"
        for api in (pilot, avsec):
            r = await api.patch(url, json={"payload": {"description": "Ajeno"}})
            assert r.status_code == 404, r.text
        assert (await maintenance.patch(url, json={"status_code": "done"})).status_code == 403


class TestPeopleAndCargo:
    async def create(self, api, **payload):
        return await api.post(
            TICKETS,
            json={
                "type_code": "operation",
                "title": "Mixto",
                "payload": {**OPERATION, "departure_time": next_departure(), **payload},
                "passengers": [
                    {
                        "full_name": "Ana Rojas",
                        "document": f"V{uuid.uuid4().int % 10**8:08d}",
                        "nationality": "VE",
                        "birth_date": "1985-03-10",
                    }
                ],
            },
        )

    async def test_rav_91_takes_both(self, general):
        r = await self.create(general, service_type=["passengers", "cargo"])
        assert r.status_code == 201, r.text

    async def test_dangerous_goods_split_the_flight(self, general):
        r = await self.create(general, service_type=["passengers", "cargo"], dangerous_goods=True)
        assert r.status_code == 422 and "peligrosa" in r.text

    async def test_marking_dangerous_goods_later_is_checked_too(self, general):
        report = (await self.create(general, service_type=["passengers", "cargo"])).json()
        ticket_id = report["parent_id"] or report["id"]
        r = await general.patch(
            f"{TICKETS}{ticket_id}/", json={"payload": {"dangerous_goods": True}}
        )
        assert r.status_code == 422 and "peligrosa" in r.text
