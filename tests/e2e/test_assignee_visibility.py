"""The detail tells when the responsible person or role cannot open the ticket."""

from tests.e2e.conftest import API
from tests.e2e.tickets_support import make_operation, ticket_url


async def user(logged, name: str):
    api, body = await logged(f"{name}@transvalor.com")
    return api, body["user"]


async def make_expense(api, operation, **extra):
    body = {
        "type_code": "expense",
        "parent_id": operation["id"],
        "payload": {"concept": "ice", "amount": 5, "currency": "USD"},
        **extra,
    }
    r = await api.post(f"{API}/tickets/", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def seen_by(api, ticket):
    r = await api.get(ticket_url(ticket))
    assert r.status_code == 200, r.text
    return r.json()["assignee_can_view"]


async def test_a_person_whose_role_cannot_open_the_ticket_is_flagged(logged):
    su, _ = await user(logged, "super")
    _, avsec = await user(logged, "avsec")
    _, admin = await user(logged, "admin")
    operation = await make_operation(su)

    lost = await make_expense(su, operation, assigned_user_id=avsec["id"])
    assert await seen_by(su, lost) is False

    moved = await su.patch(ticket_url(lost), json={"assigned_user_id": admin["id"]})
    assert moved.status_code == 200, moved.text
    assert await seen_by(su, lost) is True


async def test_a_responsible_role_is_checked_when_there_is_no_person(logged):
    su, _ = await user(logged, "super")
    _, avsec = await user(logged, "avsec")
    _, admin = await user(logged, "admin")
    operation = await make_operation(su)
    lost = await make_expense(su, operation, assigned_role_id=avsec["role_id"])
    fine = await make_expense(su, operation, assigned_role_id=admin["role_id"])
    assert await seen_by(su, lost) is False
    assert await seen_by(su, fine) is True


async def test_a_deactivated_person_is_flagged(logged):
    su, _ = await user(logged, "super")
    _, admin = await user(logged, "admin")
    ticket = await make_expense(su, await make_operation(su), assigned_user_id=admin["id"])
    off = await su.patch(f"{API}/users/{admin['id']}/", json={"is_active": False})
    assert off.status_code == 200, off.text
    try:
        assert await seen_by(su, ticket) is False
    finally:
        await su.patch(f"{API}/users/{admin['id']}/", json={"is_active": True})


async def test_a_role_with_a_limited_view_does_not_receive_it(logged):
    su, _ = await user(logged, "super")
    pilot, _ = await user(logged, "piloto")
    operation = await make_operation(su)
    assert await seen_by(su, operation) is True
    assert await seen_by(pilot, operation) is None


async def test_the_ticket_is_only_offered_to_people_who_can_open_it(logged):
    executive, _ = await user(logged, "gerencia")
    su, _ = await user(logged, "super")
    ticket = await make_expense(su, await make_operation(su))
    r = await executive.get(f"{ticket_url(ticket)}assignees/")
    assert r.status_code == 200, r.text
    assert all(set(person) == {"id", "full_name", "role_name"} for person in r.json())
    ids = {person["id"] for person in r.json()}
    assert (await user(logged, "admin"))[1]["id"] in ids
    assert (await user(logged, "avsec"))[1]["id"] not in ids

    chosen = (await user(logged, "piloto"))[1]["id"]
    moved = await executive.patch(ticket_url(ticket), json={"assigned_user_id": chosen})
    assert moved.status_code == 200 and moved.json()["assigned_user_id"] == chosen
    cleared = await executive.patch(ticket_url(ticket), json={"assigned_user_id": None})
    assert cleared.status_code == 200 and cleared.json()["assigned_user_id"] is None


async def test_who_cannot_reassign_does_not_get_the_people(logged):
    su, _ = await user(logged, "super")
    ticket = await make_operation(su)
    for name in ("piloto", "admin", "avsec", "tierra", "mantenimiento"):
        api, _ = await user(logged, name)
        assert (await api.get(f"{ticket_url(ticket)}assignees/")).status_code == 403


async def test_people_of_an_unknown_ticket_is_404(logged):
    su, _ = await user(logged, "super")
    r = await su.get(f"{API}/tickets/00000000-0000-0000-0000-000000000000/assignees/")
    assert r.status_code == 404
