"""Captain and copilot write only their own duties: no manual status, no other role's step,
no title. What they write lands in the ticket history."""

from tests.e2e.tickets_support import (
    children,
    history,
    make_expense,
    make_operation,
    patch,
)


async def report_of(api, op):
    return (await children(api, op, type_code="technical_report"))[0]


class TestStatus:
    async def test_the_pilot_cannot_move_the_status(self, pilot):
        op = await make_operation(pilot)
        report = await report_of(pilot, op)
        r = await patch(pilot, report, status_code="in_review")
        assert r.status_code == 403

    async def test_gerencia_still_moves_it(self, general, pilot):
        op = await make_operation(pilot)
        report = await report_of(general, op)
        assert (await patch(general, report, status_code="in_review")).status_code == 200

    async def test_ground_cannot_manage_the_technical_report(self, ground, pilot):
        op = await make_operation(pilot)
        report = await report_of(pilot, op)
        assert (await patch(ground, report, status_code="in_review")).status_code == 403
        assert (await patch(ground, report, title="Otro título")).status_code == 403
        assert (
            await patch(ground, report, payload={"description": "Otra falla"})
        ).status_code == 403


class TestFields:
    async def test_the_pilot_fills_its_own_step(self, pilot):
        op = await make_operation(pilot)
        report = await report_of(pilot, op)
        r = await patch(pilot, report, payload={"description": "Luz de aviso intermitente"})
        assert r.status_code == 200, r.text
        assert r.json()["payload"]["description"] == "Luz de aviso intermitente"

    async def test_the_change_is_in_the_history(self, pilot):
        op = await make_operation(pilot)
        report = await report_of(pilot, op)
        await patch(pilot, report, payload={"description": "Vibración en la hélice"})
        events = await history(pilot, report)
        assert any("Vibración en la hélice" in str(e) for e in events)

    async def test_another_role_step_is_403_and_names_the_field(self, pilot):
        op = await make_operation(pilot)
        report = await report_of(pilot, op)
        r = await patch(pilot, report, payload={"requires_workshop": True})
        assert r.status_code == 403
        assert "otro rol" in r.text

    async def test_ground_support_fields_are_not_the_pilot_s(self, pilot):
        op = await make_operation(pilot)
        r = await patch(pilot, op, payload={"dispatcher": "Juan Pérez"})
        assert r.status_code == 403

    async def test_echoing_unchanged_values_of_other_roles_is_fine(self, pilot):
        op = await make_operation(pilot)
        report = await report_of(pilot, op)
        payload = {**report["payload"], "description": "Nada que reportar"}
        assert (await patch(pilot, report, payload=payload)).status_code == 200

    async def test_the_title_is_not_the_pilot_s(self, pilot):
        op = await make_operation(pilot)
        report = await report_of(pilot, op)
        assert (await patch(pilot, report, title="Otro título")).status_code == 403

    async def test_maintenance_keeps_its_own_fields(self, maintenance, pilot):
        op = await make_operation(pilot)
        report = await report_of(maintenance, op)
        r = await patch(maintenance, report, payload={"requires_workshop": True})
        assert r.status_code == 200, r.text


class TestClientRequest:
    """The request belongs to Gerencia General. The crew adjusts only the route as flown."""

    async def test_the_pilot_cannot_change_the_request(self, pilot):
        op = await make_operation(pilot)
        for change in ({"observations": "Otra cosa"}, {"catering": True}):
            r = await patch(pilot, op, payload=change)
            assert r.status_code == 403, (change, r.text)

    async def test_nor_the_dispatch_instruction(self, pilot):
        op = await make_operation(pilot)
        for change in ({"fbo_processed": True}, {"inac_permit": True}):
            r = await patch(pilot, op, payload=change)
            assert r.status_code == 403, (change, r.text)

    async def test_the_pilot_adjusts_the_route_as_flown(self, pilot):
        op = await make_operation(pilot, destination_time="11:00")
        r = await patch(pilot, op, payload={"destination_time": "11:20"})
        assert r.status_code == 200, r.text
        assert r.json()["payload"]["destination_time"] == "11:20"

    async def test_the_pilot_adds_stops_to_the_planned_route(self, pilot):
        op = await make_operation(pilot, service_condition=["drop_off"])
        changed = await patch(
            pilot,
            op,
            payload={"service_condition": ["drop_off", "stopover"], "stops": "SVBC\nSVSA"},
        )
        assert changed.status_code == 200, changed.text
        payload = changed.json()["payload"]
        assert payload["service_condition"] == ["drop_off", "stopover"]
        assert payload["stops"] == "SVBC\nSVSA"

    async def test_the_pilot_assigns_stops_to_all_parts_of_the_route(self, pilot):
        op = await make_operation(
            pilot,
            service_condition=["round_trip"],
            departure_time="08:00",
            destination_time="10:00",
            return_time="12:00",
            return_arrival_time="14:00",
            return_destination="SVMI",
        )
        stops = "SVBC 09:00\nSVSA 11:00 @after_destination\nSVBC 13:00 @return\nSVSA 15:00 @after_return"
        changed = await patch(
            pilot, op, payload={"service_condition": ["round_trip", "stopover"], "stops": stops}
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["payload"]["stops"] == stops
        invalid = await patch(pilot, op, payload={"stops": stops.replace("15:00", "13:30")})
        assert invalid.status_code == 422, invalid.text

    async def test_a_stop_has_arrival_departure_and_distinct_airports(self, pilot):
        op = await make_operation(
            pilot,
            date="2099-12-01",
            service_condition=["drop_off"],
            departure_time="08:00",
            destination_time="09:30",
        )
        stops = "SVBC 08:30 @departureTime=09:00"
        changed = await patch(
            pilot, op, payload={"service_condition": ["drop_off", "stopover"], "stops": stops}
        )
        assert changed.status_code == 200, changed.text
        payload = changed.json()["payload"]
        assert payload["stops"] == stops
        assert payload["operated_minutes"] == 60 and payload["actt"] == "1.0"
        invalid = await patch(pilot, op, payload={"stops": stops.replace("SVBC", "SVMI")})
        assert invalid.status_code == 422, invalid.text
        invalid = await patch(pilot, op, payload={"origin": "SVBC"})
        assert invalid.status_code == 422, invalid.text
        invalid = await patch(pilot, op, payload={"stops": stops.replace("09:00", "08:10")})
        assert invalid.status_code == 422, invalid.text

    async def test_gerencia_still_edits_the_request(self, general, pilot):
        op = await make_operation(pilot)
        r = await patch(general, op, payload={"observations": "Cliente pide puntualidad"})
        assert r.status_code == 200, r.text


class TestOwnExpense:
    async def test_the_pilot_corrects_its_open_expense(self, pilot):
        op = await make_operation(pilot)
        expense = await make_expense(pilot, op, amount=100)
        r = await patch(pilot, expense, payload={"amount": 120})
        assert r.status_code == 200, r.text
        assert (await patch(pilot, expense, title="Combustible corregido")).status_code == 403

    async def test_but_not_its_status(self, pilot):
        op = await make_operation(pilot)
        expense = await make_expense(pilot, op, amount=100)
        assert (await patch(pilot, expense, status_code="verified")).status_code == 403

    async def test_nor_an_expense_someone_else_opened(self, pilot, accounting):
        op = await make_operation(pilot)
        expense = await make_expense(accounting, op, amount=100)
        assert (await patch(pilot, expense, payload={"amount": 1})).status_code == 404
