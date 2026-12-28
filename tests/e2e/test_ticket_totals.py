"""GET /tickets/totals/: both currencies and the breakdown by concept."""

import uuid

from tests.e2e.closing_support import decide, totals
from tests.e2e.attachments_support import record_payment
from tests.e2e.conftest import API
from tests.e2e.tickets_support import make_expense, make_operation


async def verify_expense(accounting, expense):
    await record_payment(accounting, expense, invoice=True)
    answer = await decide(accounting, expense, "verify")
    assert answer.status_code == 201, answer.text


async def reject_expense(accounting, expense):
    answer = await decide(accounting, expense, "verify", "rejected")
    assert answer.status_code == 201, answer.text


def by_currency(body: dict) -> dict:
    return {c["currency"]: c for c in body["by_currency"]}


def by_concept(body: dict) -> dict:
    return {c["label"]: c for c in body["by_concept"]}


class TestShape:
    async def test_an_operation_without_expenses_totals_zero(self, general):
        body = await totals(general, parent_id=(await make_operation(general))["id"])
        assert body["base_currency"] == "USD"
        assert body["committed_base"] == body["pending_base"] == body["excluded_base"] == 0
        assert body["by_currency"] == [] and body["by_concept"] == []

    async def test_a_dollar_expense(self, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, amount=100)
        body = await totals(general, parent_id=op["id"])
        usd = by_currency(body)["USD"]
        assert usd["amount"] == 100 and usd["amount_base"] == 100 and usd["count"] == 1
        assert usd["currency_name"]

    async def test_both_currencies_are_kept_apart(self, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, amount=100, currency="USD")
        await make_expense(pilot, op, amount=5000, currency="VES")
        body = await totals(general, parent_id=op["id"])
        cur = by_currency(body)
        assert cur["USD"]["amount"] == 100 and cur["VES"]["amount"] == 5000
        assert cur["VES"]["amount_base"] == 50
        assert body["pending_base"] == 150

    async def test_amounts_add_up_per_currency(self, general, pilot):
        op = await make_operation(general)
        for amount in (10.10, 20.20, 30.30):
            await make_expense(pilot, op, amount=amount)
        usd = by_currency(await totals(general, parent_id=op["id"]))["USD"]
        assert usd["amount"] == 60.6 and usd["count"] == 3

    async def test_money_is_rounded_to_cents(self, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, amount=0.1)
        await make_expense(pilot, op, amount=0.2)
        assert by_currency(await totals(general, parent_id=op["id"]))["USD"]["amount"] == 0.3

    async def test_by_concept_uses_the_catalog_labels(self, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, concept="fuel", amount=100)
        await make_expense(pilot, op, concept="fuel", amount=50)
        await make_expense(pilot, op, concept="catering", amount=30)
        body = await totals(general, parent_id=op["id"])
        concepts = by_concept(body)
        assert (
            concepts["Combustible"]["amount_base"] == 150 and concepts["Combustible"]["count"] == 2
        )
        assert concepts["Catering"]["amount_base"] == 30
        assert concepts["Combustible"]["key"] == "fuel"

    async def test_concepts_are_ordered_by_amount_desc(self, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, concept="catering", amount=30)
        await make_expense(pilot, op, concept="fuel", amount=500)
        amounts = [
            c["amount_base"] for c in (await totals(general, parent_id=op["id"]))["by_concept"]
        ]
        assert amounts == sorted(amounts, reverse=True)

    async def test_a_foreign_currency_expense_is_counted_at_its_frozen_rate(self, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, amount=400, currency="VES")
        assert (await totals(general, parent_id=op["id"]))["pending_base"] == 4

    async def test_the_day_rate_values_a_bolivar_expense(self, admin):
        day = "2099-06-20"
        created = await admin.post(
            f"{API}/catalog-items/",
            json={
                "catalog": "daily_rates",
                "name": "tasa",
                "code": day,
                "extra": '{"usd": 50, "eur": 55}',
            },
        )
        assert created.status_code == 201, created.text
        op = await make_operation(admin)
        expense = await make_expense(admin, op, amount=400, currency="VES", expense_date=day)
        assert expense["payload"]["exchange_rate"] == 50
        assert expense["money"]["amount_base"] == 8


class TestStatesAreKeptApart:
    async def test_open_expense_is_pending(self, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, amount=100)
        body = await totals(general, parent_id=op["id"])
        assert body["pending_base"] == 100 and body["committed_base"] == 0

    async def test_a_verified_expense_is_committed(self, general, pilot, accounting):
        op = await make_operation(general)
        e = await make_expense(pilot, op, amount=100)
        await verify_expense(accounting, e)
        body = await totals(general, parent_id=op["id"])
        assert body["committed_base"] == 100 and body["pending_base"] == 0

    async def test_a_rejected_expense_is_excluded(self, general, pilot, accounting):
        op = await make_operation(general)
        e = await make_expense(pilot, op, amount=100)
        await reject_expense(accounting, e)
        body = await totals(general, parent_id=op["id"])
        assert body["excluded_base"] == 100
        assert body["committed_base"] == body["pending_base"] == 0

    async def test_all_three_buckets_at_once(self, general, pilot, accounting):
        op = await make_operation(general)
        a, b = await make_expense(pilot, op, amount=100), await make_expense(pilot, op, amount=30)
        c = await make_expense(pilot, op, amount=7)
        await verify_expense(accounting, a)
        await reject_expense(accounting, c)
        body = await totals(general, parent_id=op["id"])
        assert (body["committed_base"], body["pending_base"], body["excluded_base"]) == (100, 30, 7)

    async def test_status_filter_narrows_the_sum(self, general, pilot, accounting):
        op = await make_operation(general)
        a, _ = await make_expense(pilot, op, amount=100), await make_expense(pilot, op, amount=30)
        await verify_expense(accounting, a)
        body = await totals(general, parent_id=op["id"], status_code="verified")
        assert body["committed_base"] == 100 and body["pending_base"] == 0


class TestFilters:
    async def test_other_operations_are_left_out(self, general, pilot):
        a, b = await make_operation(general), await make_operation(general)
        await make_expense(pilot, b, amount=999)
        assert (await totals(general, parent_id=a["id"]))["pending_base"] == 0

    async def test_date_range_uses_the_accounting_date(self, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, amount=10, expense_date="2019-03-10")
        await make_expense(pilot, op, amount=20, expense_date="2019-04-10")
        body = await totals(
            general, parent_id=op["id"], **{"from": "2019-04-01", "to": "2019-04-30"}
        )
        assert body["pending_base"] == 20

    async def test_the_last_day_of_the_range_is_included(self, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, amount=10, expense_date="2019-04-30")
        body = await totals(
            general, parent_id=op["id"], **{"from": "2019-04-30", "to": "2019-04-30"}
        )
        assert body["pending_base"] == 10

    async def test_filter_by_aircraft(self, general, pilot):
        op = await make_operation(general, aircraft="YV2323")
        await make_expense(pilot, op, amount=15)
        body = await totals(general, parent_id=op["id"], aircraft="yv2323")
        assert body["pending_base"] == 15
        assert (await totals(general, parent_id=op["id"], aircraft="YV0000"))["pending_base"] == 0

    async def test_type_filter_to_operations_has_no_money(self, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, amount=15)
        body = await totals(general, parent_id=op["id"], type_code="technical_report")
        assert body["pending_base"] == 0

    async def test_search_text_narrows_the_set(self, general, pilot):
        op = await make_operation(general)
        token = uuid.uuid4().hex[:8]
        from tests.e2e.tickets_support import post_expense

        await post_expense(pilot, op, title=f"Hielo {token}", amount=11)
        await make_expense(pilot, op, amount=500)
        assert (await totals(general, parent_id=op["id"], q=token))["pending_base"] == 11

    async def test_open_filter(self, general, pilot, accounting):
        op = await make_operation(general)
        a = await make_expense(pilot, op, amount=100)
        await make_expense(pilot, op, amount=30)
        await verify_expense(accounting, a)
        assert (await totals(general, parent_id=op["id"], open="true"))["pending_base"] == 30

    async def test_bad_dates_are_422(self, general):
        for bad in ("junk", "2019-13-01", "2019-02-30"):
            r = await general.get(f"{API}/tickets/totals/?from={bad}")
            assert r.status_code == 422, bad

    async def test_a_bad_uuid_is_422(self, general):
        assert (await general.get(f"{API}/tickets/totals/?parent_id=zz")).status_code == 422

    async def test_unknown_or_internal_filters_are_ignored(self, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, amount=15)
        r = await general.get(
            f"{API}/tickets/totals/?parent_id={op['id']}&password_hash=x&amount_base=1&deleted=1"
        )
        assert r.status_code == 200 and r.json()["pending_base"] == 15

    async def test_the_sum_matches_the_listing(self, general, pilot):
        op = await make_operation(general)
        for amount in (12, 7.5, 3.25):
            await make_expense(pilot, op, amount=amount)
        rows = (
            await general.get(f"{API}/tickets/?parent_id={op['id']}&type_code=expense&limit=100")
        ).json()["data"]
        assert (
            round(sum(r["money"]["amount_base"] for r in rows), 2)
            == (await totals(general, parent_id=op["id"]))["pending_base"]
        )


class TestPermissionAndScope:
    async def test_requires_login(self, anon):
        assert (await anon.get(f"{API}/tickets/totals/")).status_code == 401

    async def test_a_role_without_analytics_gets_403(self, new_account):
        api, _, _ = await new_account(["tickets.view"])
        assert (await api.get(f"{API}/tickets/totals/")).status_code == 403

    async def test_analytics_without_ticket_view_is_403_or_empty(self, new_account, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, amount=15)
        only, _, _ = await new_account(["analytics.view"])
        r = await only.get(f"{API}/tickets/totals/?parent_id={op['id']}")
        assert r.status_code in (200, 403)
        if r.status_code == 200:
            assert r.json()["pending_base"] == 0

    async def test_a_viewer_of_other_types_sees_no_money(self, new_account, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, amount=15)
        viewer, _, _ = await new_account(["analytics.view", "tickets.view.operation"])
        body = await totals(viewer, parent_id=op["id"])
        assert body["pending_base"] == 0 and body["by_currency"] == []

    async def test_a_viewer_of_expenses_sees_them(self, new_account, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, amount=15)
        viewer, _, _ = await new_account(["analytics.view", "tickets.view.expense"])
        assert (await totals(viewer, parent_id=op["id"]))["pending_base"] == 15

    async def test_the_scope_is_the_same_as_the_listing(self, new_account, general, pilot):
        op = await make_operation(general)
        await make_expense(pilot, op, amount=15)
        viewer, _, _ = await new_account(["analytics.view", "tickets.view.technical_report"])
        listing = (
            await viewer.get(f"{API}/tickets/?parent_id={op['id']}&type_code=expense")
        ).json()
        assert listing["total"] == 0
        assert (await totals(viewer, parent_id=op["id"]))["pending_base"] == 0

    async def test_totals_is_not_read_as_a_ticket_id(self, general):
        r = await general.get(f"{API}/tickets/totals/")
        assert r.status_code == 200 and "base_currency" in r.json()
