"""Expected expenses, the leg of an expense and its earliest date (meeting of 30 December)."""

from datetime import date, timedelta

from tests.e2e.conftest import API
from tests.e2e.tickets_support import make_expense, make_operation, patch, post_expense

BACK = {"return_origin": "PZO", "return_destination": "SVMI"}


def url(operation: dict) -> str:
    return f"{API}/tickets/{operation['id']}/expense-forecast/"


async def test_administration_sees_what_the_flight_will_cost(admin, ground):
    operation = await make_operation(admin, **BACK)
    saved = await patch(ground, operation, payload={"tow_count": 3, "tow_unit_price": 25})
    assert saved.status_code == 200, saved.text
    body = (await admin.get(url(operation))).json()
    assert body["total_base"] == 75 and body["legs"] == ["SVMI-PZO", "PZO-SVMI"]
    lines = {line["concept"]: line for line in body["lines"]}
    assert lines["towing"]["state"] == "known"
    assert lines["dosa"]["quantity"] == 2 and body["missing"] == ["dosa"]


async def test_the_last_price_is_suggested_and_only_expense_viewers_see_payments(admin, ground):
    first = await make_operation(admin)
    await patch(ground, first, payload={"tow_count": 1, "tow_unit_price": 31.5})
    await make_expense(admin, first, concept="dosa", amount=140)
    second = await make_operation(admin)
    before = (await ground.get(url(second))).json()
    assert before["tow_reference"]["amount_base"] == 31.5, "known before writing the tows"
    await patch(ground, second, payload={"tow_count": 2})
    seen = {x["concept"]: x for x in (await admin.get(url(second))).json()["lines"]}
    assert seen["towing"]["reference"]["amount_base"] == 31.5
    assert seen["dosa"]["reference"]["amount_base"] == 140
    tower = await ground.get(url(second))
    assert tower.status_code == 200, tower.text
    lines = {x["concept"]: x for x in tower.json()["lines"]}
    assert lines["towing"]["reference"] and lines["dosa"]["reference"] is None


async def test_who_may_not_see_expenses_gets_no_forecast(admin, maintenance, anon, new_account):
    operation = await make_operation(admin)
    assert (await anon.get(url(operation))).status_code == 401
    limited, _, _ = await new_account(["tickets.view.operation"])
    assert (await limited.get(url(operation))).status_code == 403
    expense = await make_expense(admin, operation)
    assert (await admin.get(url(expense))).status_code == 404
    stranger, _, _ = await new_account(["tickets.view.expense"])
    assert (await stranger.get(url(operation))).status_code == 404


async def test_the_crew_does_not_see_what_the_company_pays(admin, pilot):
    operation = await make_operation(admin)
    await make_expense(admin, operation, concept="dosa", amount=140)
    assert (await pilot.get(url(operation))).status_code == 403


async def test_an_expense_names_a_leg_of_its_own_flight(admin):
    operation = await make_operation(admin, **BACK)
    expense = await make_expense(admin, operation, leg="PZO-SVMI")
    assert expense["payload"]["leg"] == "PZO-SVMI"
    refused = await post_expense(admin, operation, leg="SVMI-SKBO")
    assert refused.status_code == 422, refused.text
    assert (await patch(admin, expense, payload={"leg": "X-Y"})).status_code == 422
    assert (await patch(admin, expense, payload={"notes": "igual"})).status_code == 200


async def test_an_expense_is_never_older_than_its_ticket(admin):
    operation = await make_operation(admin)
    before = (date.today() - timedelta(days=3)).isoformat()
    refused = await post_expense(admin, operation, expense_date=before)
    assert refused.status_code == 422 and "anterior al ticket" in refused.text
    later = (date.today() + timedelta(days=1)).isoformat()
    assert (await post_expense(admin, operation, expense_date=later)).status_code == 201


async def test_administration_is_told_when_ground_support_finishes(admin, ground, accounting):
    operation = await make_operation(admin, **BACK)
    await patch(ground, operation, payload={"tow_count": 3, "tow_unit_price": 25})
    done = await ground.post(
        f"{API}/tickets/{operation['id']}/decisions/",
        json={"step_code": "ground", "decision": "done"},
    )
    assert done.status_code == 201, done.text

    def mine(rows: list[dict]) -> list[dict]:
        return [
            row
            for row in rows
            if row["kind"] == "expense_forecast" and row["ticket_id"] == operation["id"]
        ]

    notices = mine((await accounting.get(f"{API}/notifications/?limit=50")).json()["data"])
    assert len(notices) == 1 and "3 remolques × 25 USD" in notices[0]["body"]
    assert not mine((await ground.get(f"{API}/notifications/?limit=50")).json()["data"])


async def test_a_recorded_dosa_leaves_the_missing_list_and_hides_its_amount(admin, ground):
    operation = await make_operation(admin)
    await make_expense(admin, operation, concept="dosa", amount=140)
    body = (await admin.get(url(operation))).json()
    dosa = {line["concept"]: line for line in body["lines"]}["dosa"]
    assert (dosa["state"], dosa["registered"], dosa["amount_base"]) == ("registered", 1, 140)
    assert body["missing"] == []
    seen = {x["concept"]: x for x in (await ground.get(url(operation))).json()["lines"]}["dosa"]
    assert seen["state"] == "registered" and seen["amount_base"] is None
    assert seen["reference"] is None
