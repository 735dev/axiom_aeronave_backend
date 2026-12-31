"""HTTP-only helpers shared by the ticket E2E files."""

from __future__ import annotations

import itertools
import os
import uuid
from datetime import date, timedelta
from uuid import UUID

import asyncpg

from tests.e2e.conftest import API, Api

# The operation cannot be saved on a past day. Keep the shared fixture ahead of today.
FUTURE_DAY = (date.today() + timedelta(days=40)).isoformat()
OPERATION = {
    "date": FUTURE_DAY,
    "origin": "SVMI",
    "destination": "PZO",
    "aircraft": "YV2323",
    "departure_time": "08:00",
}
EXPENSE = {"concept": "fuel", "amount": 100, "currency": "USD"}
TICKETS = f"{API}/tickets/"
# The same tail, day and hour is now a real reservation. Each helper call takes its own hour
# unless the test asked for one.
_slots = itertools.count()


def reset_departures() -> None:
    global _slots
    _slots = itertools.count()


def next_departure() -> str:
    """A free minute on the shared test day, so two creates do not reserve the same tail."""
    n = next(_slots)
    return f"{6 + (n // 60) % 12:02d}:{n % 60:02d}"


def ticket_url(ticket: dict | str, suffix: str = "") -> str:
    ticket_id = ticket if isinstance(ticket, str) else ticket["id"]
    return f"{TICKETS}{ticket_id}/{suffix}"


async def _general_manager(api: Api) -> Api:
    """Gerencia General opens the operation. Used when the caller no longer can."""
    session = Api(api.app)
    response = await session.login("gerencia@transvalor.com")
    assert response.status_code == 200, response.text
    return Api(api.app, session.ip, response.json()["token"])


async def _operations_desk(api: Api) -> Api:
    """Gerencia General holds the dispatch instruction (FBO, INAC). The crew does not."""
    session = Api(api.app)
    response = await session.login("gerencia@transvalor.com")
    assert response.status_code == 200, response.text
    return Api(api.app, session.ip, response.json()["token"])


async def make_operation(api: Api, title: str = "Vuelo de prueba", **payload) -> dict:
    """Creates an operation. A caller without `tickets.create.operation` is not the opener:
    Gerencia General creates it so the rest of the test still has an expediente.

    `fbo_processed` belongs to the instruction, which Gerencia General edits after the opening.
    """
    slot = dict(payload)
    mark_fbo = "fbo_processed" in slot
    fbo_processed = slot.pop("fbo_processed", None)
    if "departure_time" not in slot:
        slot["departure_time"] = next_departure()
    body = {"type_code": "operation", "title": title, "payload": {**OPERATION, **slot}}
    r = await api.post(TICKETS, json=body)
    if r.status_code == 403:
        r = await (await _general_manager(api)).post(TICKETS, json=body)
    assert r.status_code == 201, r.text
    ticket = r.json()
    if not mark_fbo:
        return ticket
    updated = await patch(
        await _operations_desk(api), ticket, payload={"fbo_processed": fbo_processed}
    )
    assert updated.status_code == 200, updated.text
    return updated.json()


async def opened_on(operation: dict | str, day: str) -> None:
    """Moves the opening of a flight back: an expense is never older than its ticket."""
    operation_id = operation if isinstance(operation, str) else operation["id"]
    dsn = os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(
            "UPDATE ticket SET created_at = LEAST(created_at, $2::date + time '12:00') WHERE id = $1",
            UUID(operation_id),
            date.fromisoformat(day),
        )
    finally:
        await conn.close()


async def make_expense(api: Api, parent: dict | str, **payload) -> dict:
    """An expense dated in the past belongs to a flight opened by then."""
    if payload.get("expense_date"):
        await opened_on(parent, payload["expense_date"])
    r = await post_expense(api, parent, **payload)
    assert r.status_code == 201, r.text
    return r.json()


async def post_expense(api: Api, parent: dict | str, title: str = "Gasto de prueba", **payload):
    parent_id = parent if isinstance(parent, str) else parent["id"]
    return await api.post(
        TICKETS,
        json={
            "type_code": "expense",
            "title": title,
            "parent_id": parent_id,
            "payload": {**EXPENSE, **payload},
        },
    )


async def get_ticket(api: Api, ticket: dict | str) -> dict:
    r = await api.get(ticket_url(ticket))
    assert r.status_code == 200, r.text
    return r.json()


async def children(api: Api, parent: dict | str, **query) -> list[dict]:
    parent_id = parent if isinstance(parent, str) else parent["id"]
    params = "&".join(
        f"{k}={v}" for k, v in {"parent_id": parent_id, "limit": 100, **query}.items()
    )
    r = await api.get(f"{TICKETS}?{params}")
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def history(api: Api, ticket: dict | str) -> list[dict]:
    r = await api.get(ticket_url(ticket, "history/?limit=100"))
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def patch(api: Api, ticket: dict | str, **body):
    return await api.patch(ticket_url(ticket), json=body)


def new_key() -> str:
    return f"key-{uuid.uuid4().hex}"


async def type_by_code(api: Api, code: str) -> dict:
    r = await api.get(f"{API}/ticket-types/")
    assert r.status_code == 200, r.text
    return next(t for t in r.json() if t["code"] == code)


async def rules_of(api: Api, type_code: str = "expense") -> list[dict]:
    r = await api.get(f"{API}/rules/?type_code={type_code}")
    assert r.status_code == 200, r.text
    return r.json()


async def rule_named(api: Api, fragment: str) -> dict:
    return next(r for r in await rules_of(api) if fragment in r["name"])


def field(key: str, label: str | None = None, type_: str = "text", **extra) -> dict:
    return {"key": key, "label": label or key.title(), "type": type_, **extra}


def status(code: str, name: str | None = None, **extra) -> dict:
    return {"code": code, "name": name or code.title(), **extra}


def type_body(code: str | None = None, **over) -> dict:
    suffix = uuid.uuid4().hex[:6]
    body = {
        "name": f"Tipo {suffix}",
        "code": code or f"tipo_{suffix}",
        "is_root": False,
        "fields": [field("detail", "Detalle", "text", required=True)],
        "statuses": [
            status("open", "Abierto", is_initial=True),
            status("done", "Hecho", is_final=True),
        ],
    }
    body.update(over)
    return body
