"""An operation still «Programada» after its day expires. Only Gerencia reschedules or
cancels it; the move is in the ticket history under the system actor."""

from datetime import date, timedelta

import asyncpg

from tests.e2e.closing_support import decide
from tests.e2e.conftest import API, _plain_dsn
from tests.e2e.live_support import run_cli
from tests.e2e.tickets_support import history, make_operation, next_departure, patch, ticket_url

SCRIPT = "app.scripts.expire_operations"
PAST_DAY = (date.today() - timedelta(days=3)).isoformat()
NEW_DAY = (date.today() + timedelta(days=55)).isoformat()


async def age(ticket_id: str, day: str = PAST_DAY) -> None:
    """The public API refuses a past day. Time passing is simulated on the row."""
    conn = await asyncpg.connect(_plain_dsn())
    try:
        await conn.execute(
            "UPDATE ticket SET payload = jsonb_set(payload, '{date}', to_jsonb($1::text), true)"
            " WHERE id = $2::uuid",
            day,
            ticket_id,
        )
    finally:
        await conn.close()


def sweep() -> str:
    done = run_cli(SCRIPT)
    assert done.returncode == 0, done.stderr
    return done.stdout


async def expired_operation(api) -> dict:
    op = await make_operation(api)
    await age(op["id"])
    sweep()
    r = await api.get(ticket_url(op))
    assert r.status_code == 200, r.text
    return r.json()


class TestSweep:
    async def test_a_past_planned_operation_expires(self, general):
        op = await expired_operation(general)
        assert op["status_code"] == "expired"

    async def test_the_expiry_is_in_the_history(self, general):
        op = await expired_operation(general)
        events = await history(general, op)
        assert any("expiró" in (e.get("summary") or "") for e in events)

    async def test_its_work_shows_the_operation_expired(self, general):
        op = await expired_operation(general)
        r = await general.get(f"{API}/tickets/?parent_id={op['id']}&limit=50")
        assert r.status_code == 200, r.text
        rows = r.json()["data"]
        assert rows and all(row["parent_status_code"] == "expired" for row in rows)
        assert rows[0]["parent_status_name"] == "Expirada"

    async def test_a_future_operation_stays_planned(self, general):
        op = await make_operation(general)
        sweep()
        r = await general.get(ticket_url(op))
        assert r.json()["status_code"] == "planned"

    async def test_a_started_operation_does_not_expire(self, general):
        op = await make_operation(general)
        r = await patch(general, op, status_code="in_progress")
        assert r.status_code == 200, r.text
        await age(op["id"])
        sweep()
        assert (await general.get(ticket_url(op))).json()["status_code"] == "in_progress"

    async def test_running_twice_changes_nothing_more(self, general):
        op = await expired_operation(general)
        before = len(await history(general, op))
        sweep()
        assert len(await history(general, op)) == before


class TestWhileExpired:
    async def test_the_pilot_cannot_edit_it(self, general, pilot):
        op = await expired_operation(general)
        r = await patch(pilot, op, payload={"route_note": "Reintento"})
        assert r.status_code == 403
        assert "expiró" in r.text

    async def test_no_step_is_recorded(self, general, pilot):
        op = await expired_operation(general)
        r = await decide(pilot, op, "requirements")
        assert r.status_code == 409
        assert "expiró" in r.text

    async def test_nobody_expires_one_by_hand(self, general):
        op = await make_operation(general)
        r = await patch(general, op, status_code="expired")
        assert r.status_code == 422


class TestGerencia:
    async def test_a_new_date_sends_it_back_to_planned(self, general):
        op = await expired_operation(general)
        r = await patch(general, op, payload={"date": NEW_DAY, "departure_time": next_departure()})
        assert r.status_code == 200, r.text
        assert r.json()["status_code"] == "planned"
        events = await history(general, op)
        assert any("Programada" in str(e.get("changes")) for e in events)

    async def test_a_past_date_does_not_reactivate_it(self, general):
        op = await expired_operation(general)
        earlier = (date.today() - timedelta(days=5)).isoformat()
        r = await patch(general, op, payload={"date": earlier})
        assert r.status_code == 422
        assert (await general.get(ticket_url(op))).json()["status_code"] == "expired"

    async def test_another_field_keeps_it_expired(self, general):
        op = await expired_operation(general)
        r = await patch(general, op, title="Vuelo por reprogramar")
        assert r.status_code == 200, r.text
        assert r.json()["status_code"] == "expired"

    async def test_gerencia_cancels_it(self, general):
        op = await expired_operation(general)
        r = await patch(general, op, status_code="cancelled")
        assert r.status_code == 200, r.text
        assert r.json()["status_code"] == "cancelled"

    async def test_it_cannot_jump_to_in_progress(self, general):
        op = await expired_operation(general)
        r = await patch(general, op, status_code="in_progress")
        assert r.status_code == 422
