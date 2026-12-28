from tests.e2e.conftest import API, Api, create_user, role_by_code, role_id
from datetime import date, timedelta

from tests.e2e.tickets_support import make_operation

# The shared operation flies today+40. The stop has to be later that same route.
STOP_DAY = (date.today() + timedelta(days=41)).isoformat()

ZERO = "00000000-0000-0000-0000-000000000000"
ITEMS = f"{API}/catalog-items/"


async def find(admin, catalog, code):
    data = (await admin.get(f"{ITEMS}?catalog={catalog}&limit=100")).json()["data"]
    return next(i for i in data if i["code"] == code)


class TestCatalogDefinitions:
    async def test_lists_the_catalogs_with_counts(self, admin):
        r = await admin.get(f"{API}/catalogs/")
        body = r.json()
        assert r.status_code == 200 and isinstance(body, list) and len(body) >= 18
        counts = {c["key"]: c["items_count"] for c in body}
        assert counts["aircrafts"] >= 3 and counts["airports"] >= 5 and counts["currencies"] >= 2

    async def test_pilot_only_lists_airport_definition(self, pilot):
        r = await pilot.get(f"{API}/catalogs/")
        assert r.status_code == 200, r.text
        assert [item["key"] for item in r.json()] == ["airports"]

    async def test_catalogs_view_can(self, new_account):
        api, _, _ = await new_account(["catalogs.view"])
        assert (await api.get(f"{API}/catalogs/")).status_code == 200


class TestCatalogItemsRead:
    async def test_pilot_can_read_items_for_dropdowns(self, pilot):
        r = await pilot.get(f"{ITEMS}?catalog=aircrafts&is_active=true")
        assert r.status_code == 200
        assert {i["code"] for i in r.json()["data"]} >= {"YV2323"}

    async def test_pilot_cannot_browse_other_catalogs(self, pilot):
        assert (await pilot.get(f"{ITEMS}?catalog=expense_concepts")).status_code == 403
        all_visible = (await pilot.get(ITEMS)).json()["data"]
        assert all_visible and {item["catalog"] for item in all_visible} == {"airports"}

    async def test_filter_by_catalog(self, pilot):
        data = (await pilot.get(f"{ITEMS}?catalog=airports&limit=100")).json()["data"]
        assert data and {i["catalog"] for i in data} == {"airports"}

    async def test_unknown_catalog_filter_422(self, pilot):
        assert (await pilot.get(f"{ITEMS}?catalog=nope")).status_code == 422

    async def test_sorted_by_sort_order(self, pilot):
        orders = [
            i["sort_order"]
            for i in (await pilot.get(f"{ITEMS}?catalog=aircrafts&is_active=true")).json()["data"]
        ]
        assert orders == sorted(orders)

    async def test_search(self, pilot):
        data = (await pilot.get(f"{ITEMS}?catalog=aircrafts&is_active=true&q=king")).json()["data"]
        assert data and all("king" in i["name"].lower() for i in data)

    async def test_retrieve_by_id(self, pilot, admin):
        item = await find(admin, "airports", "SVMI")
        r = await pilot.get(f"{ITEMS}{item['id']}/")
        assert r.status_code == 200 and r.json()["code"] == "SVMI"
        aircraft = await find(admin, "aircrafts", "YV2323")
        assert (await pilot.get(f"{ITEMS}{aircraft['id']}/")).status_code == 404

    async def test_retrieve_unknown_404(self, pilot):
        assert (await pilot.get(f"{ITEMS}{ZERO}/")).status_code == 404

    async def test_requires_token(self, anon):
        assert (await anon.get(ITEMS)).status_code == 401

    async def test_active_filter(self, pilot):
        data = (await pilot.get(f"{ITEMS}?is_active=true&limit=100")).json()["data"]
        assert data and all(i["is_active"] for i in data)

    async def test_matches_seed_counts(self, admin):
        expected = {
            "expense_concepts": 9,
            "units": 4,
            "currencies": 2,
            "operation_kinds": 4,
            "operation_scopes": 2,
            "service_types": 0,
            "aircraft_statuses": 3,
            "aircrafts": 3,
            "airports": 5,
            "locations": 3,
        }
        for key, n in expected.items():
            assert (await admin.get(f"{ITEMS}?catalog={key}&limit=100")).json()["total"] >= n, key


class TestCatalogItemsWrite:
    async def test_pilot_cannot_write_other_catalogs(self, pilot, admin):
        assert (
            await pilot.post(ITEMS, json={"catalog": "units", "name": "Galón"})
        ).status_code == 403
        aircraft = await find(admin, "aircrafts", "YV2323")
        assert (
            await pilot.patch(f"{ITEMS}{aircraft['id']}/", json={"name": "xx"})
        ).status_code == 403
        assert (await pilot.delete(f"{ITEMS}{ZERO}/")).status_code == 403

    async def test_catalogs_view_cannot_write(self, new_account):
        api, _, _ = await new_account(["catalogs.view"])
        assert (
            await api.post(ITEMS, json={"catalog": "units", "name": "Galón"})
        ).status_code == 403

    async def test_create_generates_code_and_sort_order(self, admin, uniq):
        name = f"Unidad {uniq()}"
        r = await admin.post(ITEMS, json={"catalog": "units", "name": name})
        item = r.json()
        assert r.status_code == 201
        assert item["code"] and item["is_system"] is False and item["is_active"] is True
        assert item["sort_order"] >= 1

    async def test_create_with_explicit_code(self, admin, uniq):
        code = f"c{uniq()}"
        r = await admin.post(
            ITEMS,
            json={"catalog": "airports", "name": "Aeropuerto Nuevo", "code": code, "extra": "XYZ"},
        )
        assert r.status_code == 201 and r.json()["code"] == code and r.json()["extra"] == "XYZ"

    async def test_super_admin_creates_the_day_rate(self, admin):
        r = await admin.post(
            ITEMS,
            json={
                "catalog": "daily_rates",
                "name": "lo que sea",
                "code": "2099-03-15",
                "extra": '{"usd": 36.5, "eur": 40.25}',
            },
        )
        item = r.json()
        assert r.status_code == 201
        assert item["code"] == "2099-03-15" and item["name"] == "15/03/2099"
        assert item["extra"] == '{"usd":36.5,"eur":40.25}'
        again = await admin.post(
            ITEMS,
            json={
                "catalog": "daily_rates",
                "name": "otra",
                "code": "2099-03-15",
                "extra": '{"usd": 10, "eur": 11}',
            },
        )
        assert again.status_code == 422

    async def test_sync_stores_then_replaces_the_day(self, admin):
        import json

        first = await admin.post(f"{API}/exchange-rate/sync/")
        assert first.status_code == 200, first.text
        saved = first.json()
        edited = await admin.patch(
            f"{ITEMS}{saved['id']}/",
            json={"extra": '{"usd": 10, "eur": 11}'},
        )
        assert edited.status_code == 200
        again = await admin.post(f"{API}/exchange-rate/sync/")
        body = again.json()
        assert again.status_code == 200 and body["created"] is False and body["id"] == saved["id"]
        assert json.loads(body["extra"]) == {"usd": 100.0, "eur": 110.0}

    async def test_a_pilot_cannot_sync_the_day(self, pilot):
        assert (await pilot.post(f"{API}/exchange-rate/sync/")).status_code == 403

    async def test_a_rate_without_both_quotes_is_refused(self, admin):
        r = await admin.post(
            ITEMS,
            json={
                "catalog": "daily_rates",
                "name": "incompleta",
                "code": "2099-04-01",
                "extra": "36",
            },
        )
        assert r.status_code == 422

    async def test_duplicate_code_in_same_catalog_422(self, admin, uniq):
        code = f"d{uniq()}"
        await admin.post(ITEMS, json={"catalog": "airports", "name": "Uno", "code": code})
        assert (
            await admin.post(ITEMS, json={"catalog": "airports", "name": "Dos", "code": code})
        ).status_code == 422

    async def test_same_code_in_other_catalog_allowed(self, admin, uniq):
        code = f"s{uniq()}"
        assert (
            await admin.post(ITEMS, json={"catalog": "airports", "name": "Uno", "code": code})
        ).status_code == 201
        assert (
            await admin.post(ITEMS, json={"catalog": "units", "name": "Dos", "code": code})
        ).status_code == 201

    async def test_unknown_catalog_422(self, admin):
        assert (
            await admin.post(ITEMS, json={"catalog": "nope", "name": "Algo"})
        ).status_code == 422

    async def test_invalid_code_chars_422(self, admin):
        assert (
            await admin.post(ITEMS, json={"catalog": "units", "name": "Algo", "code": "a b/c"})
        ).status_code == 422

    async def test_create_ignores_forged_flags(self, admin, uniq):
        r = await admin.post(
            ITEMS,
            json={
                "catalog": "units",
                "name": f"Forjada {uniq()}",
                "is_system": True,
                "is_active": False,
            },
        )
        assert r.json()["is_system"] is False and r.json()["is_active"] is True

    async def test_update_name_and_deactivate(self, admin, uniq):
        item = (
            await admin.post(ITEMS, json={"catalog": "units", "name": f"Editable {uniq()}"})
        ).json()
        r = await admin.patch(
            f"{ITEMS}{item['id']}/", json={"name": "Renombrada", "is_active": False}
        )
        assert (
            r.status_code == 200
            and r.json()["name"] == "Renombrada"
            and r.json()["is_active"] is False
        )

    async def test_catalog_stays_and_the_code_can_change(self, admin, uniq):
        item = (await admin.post(ITEMS, json={"catalog": "units", "name": f"Fija {uniq()}"})).json()
        renamed = uniq("n")
        r = await admin.patch(
            f"{ITEMS}{item['id']}/", json={"code": renamed, "catalog": "airports"}
        )
        assert r.status_code == 200, r.text
        assert r.json()["code"] == renamed and r.json()["catalog"] == "units"

    async def test_renaming_onto_an_existing_code_is_refused(self, admin, uniq):
        taken = uniq("t")
        await admin.post(ITEMS, json={"catalog": "units", "name": "Ocupado", "code": taken})
        item = (
            await admin.post(ITEMS, json={"catalog": "units", "name": f"Libre {uniq()}"})
        ).json()
        r = await admin.patch(f"{ITEMS}{item['id']}/", json={"code": taken})
        assert r.status_code == 422
        assert (await admin.get(f"{ITEMS}{item['id']}/")).json()["code"] == item["code"]

    async def test_a_system_code_and_a_daily_rate_date_stay(self, admin):
        concepts = (await admin.get(f"{ITEMS}?catalog=expense_concepts&limit=100")).json()["data"]
        system = next(item for item in concepts if item["is_system"])
        refused = await admin.patch(f"{ITEMS}{system['id']}/", json={"code": "otro_codigo"})
        assert refused.status_code == 422
        assert (await admin.get(f"{ITEMS}{system['id']}/")).json()["code"] == system["code"]
        rate = (
            await admin.post(
                ITEMS,
                json={
                    "catalog": "daily_rates",
                    "name": "tasa",
                    "code": "2094-02-02",
                    "extra": '{"usd": 36.5, "eur": 40}',
                },
            )
        ).json()
        moved = await admin.patch(f"{ITEMS}{rate['id']}/", json={"code": "2094-02-03"})
        assert moved.status_code == 422
        assert (await admin.get(f"{ITEMS}{rate['id']}/")).json()["code"] == "2094-02-02"

    async def test_renaming_an_airport_rewrites_the_flight(self, admin, uniq):
        old = uniq("ap").upper()
        new = uniq("aq").upper()
        item = (
            await admin.post(
                ITEMS,
                json={
                    "catalog": "airports",
                    "name": "Pista de prueba",
                    "code": old,
                    "extra": "domestic",
                },
            )
        ).json()
        op = await make_operation(
            admin,
            origin=old,
            alternate=old,
            stops=f"SVMI {STOP_DAY} 09:00\n{old}",
        )
        renamed = await admin.patch(f"{ITEMS}{item['id']}/", json={"code": new.lower()})
        assert renamed.status_code == 200, renamed.text
        assert renamed.json()["code"] == new
        ticket = (await admin.get(f"{API}/tickets/{op['id']}/")).json()
        assert ticket["payload"]["origin"] == new
        assert ticket["payload"]["alternate"] == new
        assert ticket["payload"]["destination"] == "PZO"
        assert ticket["payload"]["stops"].splitlines()[1].startswith(new)
        assert old not in ticket["payload"]["stops"]
        airport_codes = [rel["code"] for rel in ticket["relations"] if rel["kind"] == "airport"]
        assert new in airport_codes and old not in airport_codes

    async def test_renaming_a_tail_moves_the_sheet_the_flight_and_the_pilot(self, admin, uniq):
        old = uniq("yv").upper()
        new = uniq("yw").upper()
        item = (
            await admin.post(ITEMS, json={"catalog": "aircrafts", "name": "Ensayo", "code": old})
        ).json()
        sheet = (
            await admin.post(
                ITEMS,
                json={"catalog": "aircraft_sheets", "name": "Ensayo", "code": old, "extra": "{}"},
            )
        ).json()
        op = await make_operation(admin, aircraft=old)
        pilot = await create_user(
            admin, f"{uniq()}@example.com", await role_id(admin, "pilot"), aircraft_id=old
        )
        renamed = await admin.patch(f"{ITEMS}{item['id']}/", json={"code": new.lower()})
        assert renamed.status_code == 200, renamed.text
        assert renamed.json()["code"] == new
        assert (await admin.get(f"{ITEMS}{sheet['id']}/")).json()["code"] == new
        ticket = (await admin.get(f"{API}/tickets/{op['id']}/")).json()
        assert ticket["aircraft_code"] == new and ticket["payload"]["aircraft"] == new
        assert (await admin.get(f"{API}/users/{pilot['id']}/")).json()["aircraft_id"] == new

    async def test_renaming_a_model_and_a_brand_keeps_the_link(self, admin, uniq):
        brand = (
            await admin.post(
                ITEMS,
                json={"catalog": "aircraft_brands", "name": f"Marca {uniq()}", "code": uniq("b")},
            )
        ).json()
        model = (
            await admin.post(
                ITEMS,
                json={
                    "catalog": "aircraft_models",
                    "name": f"Modelo {uniq()}",
                    "code": uniq("m"),
                    "extra": brand["code"],
                },
            )
        ).json()
        aircraft = (
            await admin.post(
                ITEMS,
                json={
                    "catalog": "aircrafts",
                    "name": model["name"],
                    "code": uniq("yv").upper(),
                    "extra": model["code"],
                },
            )
        ).json()
        new_model = uniq("n")
        assert (
            await admin.patch(f"{ITEMS}{model['id']}/", json={"code": new_model})
        ).status_code == 200
        assert (await admin.get(f"{ITEMS}{aircraft['id']}/")).json()["extra"] == new_model
        new_brand = uniq("c")
        assert (
            await admin.patch(f"{ITEMS}{brand['id']}/", json={"code": new_brand})
        ).status_code == 200
        assert (await admin.get(f"{ITEMS}{model['id']}/")).json()["extra"] == new_brand

    async def test_delete_unused_item(self, admin, uniq):
        item = (
            await admin.post(ITEMS, json={"catalog": "units", "name": f"Borrable {uniq()}"})
        ).json()
        assert (await admin.delete(f"{ITEMS}{item['id']}/")).status_code == 204
        assert (await admin.get(f"{ITEMS}{item['id']}/")).status_code == 404

    async def test_delete_unknown_404(self, admin):
        assert (await admin.delete(f"{ITEMS}{ZERO}/")).status_code == 404

    async def test_malformed_id_422(self, admin):
        assert (await admin.delete(f"{ITEMS}not-a-uuid/")).status_code == 422

    async def test_system_item_cannot_be_deleted_or_deactivated(self, admin):
        data = (await admin.get(f"{ITEMS}?limit=100")).json()["data"]
        system = [i for i in data if i["is_system"]]
        if not system:
            return
        assert (await admin.delete(f"{ITEMS}{system[0]['id']}/")).status_code == 422
        assert (
            await admin.patch(f"{ITEMS}{system[0]['id']}/", json={"is_active": False})
        ).status_code == 422


class TestReferentialProtection:
    async def test_aircraft_in_use_cannot_be_deleted(self, admin):
        item = await find(admin, "aircrafts", "YV2323")
        r = await admin.delete(f"{ITEMS}{item['id']}/")
        assert r.status_code == 422
        assert (await admin.get(f"{ITEMS}{item['id']}/")).status_code == 200

    async def test_location_in_use_cannot_be_deleted(self, admin):
        item = await find(admin, "locations", "charallave")
        assert (await admin.delete(f"{ITEMS}{item['id']}/")).status_code == 422

    async def test_new_item_becomes_protected_once_assigned_to_a_user(self, admin, uniq):
        code = f"loc{uniq()}"
        item = (
            await admin.post(
                ITEMS, json={"catalog": "locations", "name": "Sede Nueva", "code": code}
            )
        ).json()
        await create_user(
            admin, f"{uniq()}@example.com", await role_id(admin, "pilot"), location=code
        )
        assert (await admin.delete(f"{ITEMS}{item['id']}/")).status_code == 422

    async def test_deactivate_instead_of_delete(self, admin, uniq):
        code = f"ac{uniq()}"
        item = (
            await admin.post(ITEMS, json={"catalog": "aircrafts", "name": "YV9999", "code": code})
        ).json()
        await create_user(
            admin, f"{uniq()}@example.com", await role_id(admin, "pilot"), aircraft_id=code
        )
        assert (
            await admin.patch(f"{ITEMS}{item['id']}/", json={"is_active": False})
        ).status_code == 200

    async def test_deactivated_item_cannot_be_assigned_to_new_user(self, admin, uniq):
        code = f"ac{uniq()}"
        item = (
            await admin.post(ITEMS, json={"catalog": "aircrafts", "name": "YV8888", "code": code})
        ).json()
        await admin.patch(f"{ITEMS}{item['id']}/", json={"is_active": False})
        r = await admin.post(
            f"{API}/users/",
            json={
                "full_name": "X Y",
                "email": f"{uniq()}@example.com",
                "role_id": await role_id(admin, "pilot"),
                "aircraft_id": code,
            },
        )
        assert r.status_code == 422

    async def test_unused_item_deletable_after_creation(self, admin, uniq):
        code = f"loc{uniq()}"
        item = (
            await admin.post(
                ITEMS, json={"catalog": "locations", "name": "Sede Libre", "code": code}
            )
        ).json()
        assert (await admin.delete(f"{ITEMS}{item['id']}/")).status_code == 204

    async def test_changes_are_audited(self, admin, uniq):
        item = (
            await admin.post(ITEMS, json={"catalog": "units", "name": f"Auditada {uniq()}"})
        ).json()
        await admin.patch(f"{ITEMS}{item['id']}/", json={"name": "Auditada 2"})
        await admin.delete(f"{ITEMS}{item['id']}/")
        events = (await admin.get(f"{API}/audit/?entity=catalog&entity_id={item['id']}")).json()[
            "data"
        ]
        assert {"create", "update", "delete"} <= {e["action"] for e in events}


async def test_pilot_can_set_and_clear_runway_length(pilot, uniq):
    airport = await pilot.post(
        ITEMS,
        json={
            "catalog": "airports",
            "code": uniq("RW").upper(),
            "name": "Pista de prueba",
            "extra": "domestic",
            "runway_length_m": 1500,
        },
    )
    assert airport.status_code == 201, airport.text
    assert airport.json()["runway_length_m"] == 1500
    path = f"{ITEMS}{airport.json()['id']}/"
    updated = await pilot.patch(path, json={"runway_length_m": 1600})
    assert updated.status_code == 200, updated.text
    assert (await pilot.get(path)).json()["runway_length_m"] == 1600
    assert (await pilot.patch(path, json={"runway_length_m": 0})).status_code == 422
    cleared = await pilot.patch(path, json={"runway_length_m": None})
    assert cleared.status_code == 200, cleared.text
    assert (await pilot.get(path)).json()["runway_length_m"] is None
