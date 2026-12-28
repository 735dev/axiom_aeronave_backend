"""Clients, the people directory, and the manifest rules on an operation."""

import uuid

from tests.e2e.conftest import API
from tests.e2e.test_passengers import manifest, person, put
from tests.e2e.tickets_support import make_expense, make_operation, patch, ticket_url

BORN = "1992-04-04"


def tag() -> str:
    return uuid.uuid4().hex[:10]


def natural(number: str | None = None) -> dict:
    return {
        "full_name": f"Cliente {tag()}",
        "kind": "natural",
        "document_type": "cedula",
        "document_number": number or f"V{uuid.uuid4().int % 10**8:08d}",
    }


async def create_client(api, body: dict | None = None) -> dict:
    r = await api.post(f"{API}/clients/", json=body or natural())
    assert r.status_code == 201, r.text
    return r.json()


class TestWhoCreatesClients:
    async def test_the_pilot_cannot_browse_or_create_clients(self, ops):
        assert (await ops.get(f"{API}/clients/")).status_code == 403
        assert (await ops.post(f"{API}/clients/", json=natural())).status_code == 403

    async def test_general_management_and_administration_create_clients(self, general, accounting):
        first = await create_client(general)
        assert first["kind"] == "natural"
        assert first["code"].startswith("CL-")
        second = await create_client(general)
        assert second["code"] != first["code"]
        legal = await create_client(
            accounting,
            {
                "full_name": f"Razón {tag()}",
                "kind": "legal",
                "document_type": "rif",
                "document_number": f"J{uuid.uuid4().int % 10**8:08d}",
            },
        )
        assert legal["document_type"] == "rif" and legal["passport_number"] is None

    async def test_a_legal_client_rejects_a_passport_and_a_cedula(self, general):
        body = natural()
        body["kind"] = "legal"
        body["document_type"] = "rif"
        body["passport_number"] = "AB999"
        assert (await general.post(f"{API}/clients/", json=body)).status_code == 422
        body["passport_number"] = None
        body["document_type"] = "cedula"
        assert (await general.post(f"{API}/clients/", json=body)).status_code == 422


class TestClientOnTheOperation:
    async def test_an_operation_may_omit_the_client(self, ops):
        op = await make_operation(ops)
        assert op["client_id"] is None

    async def test_only_a_root_operation_keeps_the_client(self, ops, general, pilot):
        client = await create_client(general)
        op = await make_operation(ops)
        linked = await patch(general, op, client_id=client["id"])
        assert linked.status_code == 200, linked.text
        assert linked.json()["client_id"] == client["id"]
        assert linked.json()["client_name"] == client["full_name"]
        expense = await make_expense(pilot, op)
        refused = await patch(general, expense, client_id=client["id"])
        assert refused.status_code == 422


class TestPeople:
    async def test_operations_sees_the_directory(self, ops, general):
        client = await create_client(general)
        created = await ops.post(
            f"{API}/persons/",
            json={
                "client_id": client["id"],
                "full_name": "Luisa Dirección",
                "nationality": "VE",
                "birth_date": BORN,
                "document": f"V{uuid.uuid4().int % 10**8:08d}",
            },
        )
        assert created.status_code == 201, created.text
        listed = await ops.get(f"{API}/persons/", params={"client_id": client["id"]})
        assert listed.status_code == 200
        assert any(row["id"] == created.json()["id"] for row in listed.json()["data"])

    async def test_a_manifest_without_a_client_stays_on_the_operation(self, general):
        op = await make_operation(general)
        result = await put(general, op, [person("Sin cliente")])
        assert result.status_code == 200, result.text
        saved = result.json()
        assert saved[0]["person_id"] is None

    async def test_typing_a_person_on_a_client_operation_fills_the_directory(self, ops, general):
        client = await create_client(general)
        op = await make_operation(ops)
        assert (await patch(general, op, client_id=client["id"])).status_code == 200
        number = f"V{uuid.uuid4().int % 10**8:08d}"
        result = await put(general, op, [person("María Directorio", number, birth_date=BORN)])
        assert result.status_code == 200, result.text
        saved = result.json()
        assert saved[0]["person_id"]
        listed = await ops.get(f"{API}/persons/", params={"client_id": client["id"]})
        assert any(row["document"] == number for row in listed.json()["data"])

    async def test_the_pilot_picks_people_of_this_client_only(self, ops, general, pilot):
        client = await create_client(general)
        number = f"V{uuid.uuid4().int % 10**8:08d}"
        created = await ops.post(
            f"{API}/persons/",
            json={
                "client_id": client["id"],
                "full_name": "Ana Ya Existe",
                "nationality": "VE",
                "birth_date": BORN,
                "document": number,
            },
        )
        assert created.status_code == 201, created.text
        op = await make_operation(ops)
        assert (await patch(pilot, op, client_id=client["id"])).status_code == 403
        assert (await patch(general, op, client_id=client["id"])).status_code == 200
        assert (await pilot.get(f"{API}/clients/")).status_code == 403
        assert (await pilot.get(f"{API}/clients/{client['id']}/")).status_code == 403
        assert (await pilot.get(f"{API}/persons/")).status_code == 200
        assert (await pilot.get(ticket_url(op))).json()["client_name"] == client["full_name"]
        listed = await pilot.get(ticket_url(op, "client-people/"))
        assert listed.status_code == 200, listed.text
        assert [row["document"] for row in listed.json()] == [number]
        other = await make_operation(ops)
        assert (await pilot.get(ticket_url(other, "client-people/"))).json() == []

    async def test_a_foreign_person_needs_a_passport_and_an_international_flight_needs_expiry(
        self, general
    ):
        domestic = await make_operation(general)
        foreign = person("Hans", "", is_foreign=True, document="", nationality="DE")
        assert (await put(general, domestic, [foreign])).status_code == 422
        foreign["passport_number"] = f"P{tag()}"
        assert (await put(general, domestic, [foreign])).status_code == 422
        foreign["passport_expires_on"] = "2099-12-31"
        assert (await put(general, domestic, [foreign])).status_code == 200

        abroad = await make_operation(general, destination="MDPC")
        national = person("Nacional", f"V{uuid.uuid4().int % 10**8:08d}")
        assert (await put(general, abroad, [national])).status_code == 422
        national["passport_number"] = f"P{tag()}"
        assert (await put(general, abroad, [national])).status_code == 422
        national["passport_expires_on"] = "2031-06-01"
        saved = await put(general, abroad, [national])
        assert saved.status_code == 200, saved.text
        assert saved.json()[0]["passport_expires_on"] == "2031-06-01"
