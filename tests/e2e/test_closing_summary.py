"""GET /tickets/{id}/closing/: the consolidated summary an operation is closed from."""

from tests.e2e.attachments_support import attach, files_of, record_payment
from tests.e2e.closing_support import (
    closing,
    closing_url,
    decide,
    ready_operation,
    set_signature,
    sign,
    sign_step,
    signer_of,
    totals,
    SIGNING_STEPS,
)
from tests.e2e.conftest import API
from tests.e2e.tickets_support import (
    children,
    get_ticket,
    make_expense,
    make_operation,
    patch,
)


async def with_support(api, op, **payload):
    expense = await make_expense(api, op, **payload)
    await attach(api, expense, "factura.pdf")
    return expense


class TestScope:
    async def test_unknown_id_is_404(self, ops):
        assert (
            await ops.get(closing_url("00000000-0000-0000-0000-000000000000"))
        ).status_code == 404

    async def test_not_a_uuid_is_422_or_404(self, ops):
        assert (await ops.get(f"{API}/tickets/nope/closing/")).status_code in (404, 422)

    async def test_a_child_ticket_is_404(self, ops, pilot):
        op = await make_operation(ops)
        expense = await make_expense(pilot, op)
        assert (await ops.get(closing_url(expense))).status_code == 404

    async def test_operation_answers_200_with_its_code(self, ops):
        op = await make_operation(ops)
        body = await closing(ops, op)
        assert body["ticket_code"] == op["code"] and body["ticket_id"] == op["id"]
        assert body["closed"] is False and body["stamp"] is None

    async def test_requires_login(self, anon, ops):
        op = await make_operation(ops)
        assert (await anon.get(closing_url(op))).status_code == 401

    async def test_a_role_without_view_permission_is_403(self, new_account, ops):
        op = await make_operation(ops)
        outsider, _, _ = await new_account(["notifications.view"])
        assert (await outsider.get(closing_url(op))).status_code == 403

    async def test_a_role_that_cannot_view_operations_gets_404_not_data(self, new_account, ops):
        op = await make_operation(ops)
        only_expenses, _, _ = await new_account(["tickets.view.expense"])
        r = await only_expenses.get(closing_url(op))
        assert r.status_code == 404
        assert op["code"] not in r.text

    async def test_the_pilot_reads_it_like_any_viewer(self, pilot, ops):
        op = await make_operation(ops)
        assert (await pilot.get(closing_url(op))).status_code == 200

    async def test_error_body_has_no_traceback(self, ops):
        r = await ops.get(closing_url("00000000-0000-0000-0000-000000000000"))
        assert "Traceback" not in r.text and "sqlalchemy" not in r.text.lower()


class TestProgressByRole:
    async def test_totals_add_up_the_steps_of_the_operation_and_its_children(self, ops):
        op = await make_operation(ops)
        body = await closing(ops, op)
        assert sum(r["total"] for r in body["progress"]) > 0
        # Gerencia General abre el expediente. Planificación queda para Operaciones.
        assert sum(r["done"] for r in body["progress"]) == 0

    async def test_a_registered_step_moves_from_pending_to_done(self, ops, admin):
        op = await make_operation(admin)
        row = lambda b: next(r for r in b["progress"] if r["role_name"] == "Piloto")
        before = row(await closing(ops, op))
        assert (await decide(ops, op, "planning")).status_code == 201
        after = row(await closing(ops, op))
        assert after["done"] == before["done"] + 1
        assert any("Planificación" in p for p in before["pending"])
        assert not any("Planificación" in p for p in after["pending"])
        assert any("Firma del capitán" in p for p in after["pending"])

    async def test_pending_items_name_the_ticket_they_belong_to(self, ops):
        op = await make_operation(ops)
        report = (await children(ops, op, type_code="technical_report"))[0]
        pending = [p for r in (await closing(ops, op))["progress"] for p in r["pending"]]
        assert any(p.startswith(f"{report['code']} ·") for p in pending)

    async def test_rows_carry_role_id_and_name(self, ops):
        body = await closing(ops, await make_operation(ops))
        assert all(r["role_name"] and "total" in r for r in body["progress"])

    async def test_done_never_exceeds_total(self, ops):
        op = await ready_operation(ops)
        assert all(r["done"] <= r["total"] for r in (await closing(ops, op))["progress"])


class TestDutiesByRole:
    async def test_the_pilot_sees_only_the_pilot_row(self, pilot):
        op = await make_operation(pilot)
        rows = (await closing(pilot, op))["progress"]
        assert [r["role_name"] for r in rows] == ["Piloto"]

    async def test_maintenance_does_not_see_the_pilot_steps(self, maintenance, pilot):
        op = await make_operation(pilot)
        body = await closing(maintenance, op)
        assert {r["role_name"] for r in body["progress"]} == {"Mantenimiento"}
        assert not any(b.get("detail") == "Planificación" for b in body["blockers"])

    async def test_the_pilot_blockers_are_its_own_steps(self, pilot, general):
        op = await make_operation(pilot)
        mine = (await closing(pilot, op))["blockers"]
        everything = (await closing(general, op))["blockers"]
        assert any(b.get("detail") == "Planificación" for b in mine)
        assert len(mine) < len(everything)

    async def test_gerencia_and_superuser_see_every_role(self, general, admin, pilot):
        op = await make_operation(pilot)
        for viewer in (general, admin):
            names = {r["role_name"] for r in (await closing(viewer, op))["progress"]}
            assert {"Piloto", "Mantenimiento"} <= names

    async def test_ready_does_not_depend_on_who_asks(self, pilot, general):
        op = await make_operation(pilot)
        assert (await closing(pilot, op))["ready"] == (await closing(general, op))["ready"]

    async def test_the_permission_shows_everything_to_any_role(self, new_account, pilot):
        op = await make_operation(pilot)
        viewer, _, _ = await new_account(["tickets.view", "closing.view_all"])
        names = {r["role_name"] for r in (await closing(viewer, op))["progress"]}
        assert {"Piloto", "Mantenimiento"} <= names

    async def test_a_role_with_no_steps_sees_no_rows(self, new_account, pilot):
        op = await make_operation(pilot)
        viewer, _, _ = await new_account(["tickets.view"])
        body = await closing(viewer, op)
        assert body["progress"] == [] and body["blockers"] == []


class TestExpensesAndTotals:
    async def test_totals_equal_the_totals_endpoint_for_the_operation(self, ops, pilot, accounting):
        op = await make_operation(ops)
        await make_expense(pilot, op, amount=100, currency="USD")
        await make_expense(pilot, op, amount=5000, currency="VES")
        mine = (await closing(accounting, op))["totals"]
        other = await totals(accounting, parent_id=op["id"])
        assert mine == other
        assert sorted(c["currency"] for c in mine["by_currency"]) == ["USD", "VES"]
        assert (await pilot.get(f"{API}/tickets/totals/?parent_id={op['id']}")).status_code == 403

    async def test_every_expense_is_listed_with_support_flag_and_base(self, ops, pilot):
        op = await make_operation(ops)
        a = await with_support(pilot, op, amount=100)
        b = await make_expense(pilot, op, amount=40)
        rows = (await closing(ops, op))["expenses"]
        assert len(rows) == 2
        ra = next(r for r in rows if r["code"] == a["code"])
        rb = next(r for r in rows if r["code"] == b["code"])
        assert ra["has_support"] is True and rb["has_support"] is False
        assert ra["amount"] == 100 and ra["currency"] == "USD" and ra["concept"]
        assert ra["amount_base"] == a["money"]["amount_base"]

    async def test_concept_is_the_catalog_label_not_the_code(self, ops, pilot):
        op = await make_operation(ops)
        await make_expense(pilot, op, concept="fuel")
        assert (await closing(ops, op))["expenses"][0]["concept"] == "Combustible"

    async def test_confirmed_and_in_progress_are_separated(self, ops, pilot, accounting):
        op = await make_operation(ops)
        a = await make_expense(pilot, op, amount=100)
        b = await make_expense(pilot, op, amount=30)
        await attach(accounting, a, "factura.pdf")
        await record_payment(accounting, a)
        assert (await decide(accounting, a, "verify")).status_code == 201
        body = await closing(ops, op)
        assert body["confirmed"]["base"] == a["money"]["amount_base"]
        assert body["in_progress"]["base"] == b["money"]["amount_base"]
        assert body["confirmed"]["by_currency"][0]["amount"] == 100
        assert body["in_progress"]["by_currency"][0]["amount"] == 30

    async def test_a_rejected_expense_counts_for_neither(self, ops, pilot, accounting):
        op = await make_operation(ops)
        a = await make_expense(pilot, op, amount=100)
        assert (await patch(accounting, a, status_code="rejected")).status_code == 200
        body = await closing(ops, op)
        assert body["confirmed"]["base"] + body["in_progress"]["base"] == 0
        assert body["expenses"][0]["counts"] is False
        assert body["totals"]["excluded_base"] > 0

    async def test_other_operations_expenses_do_not_leak_in(self, ops, pilot):
        a = await make_operation(ops)
        b = await make_operation(ops)
        await make_expense(pilot, b, amount=777)
        assert (await closing(ops, a))["expenses"] == []

    async def test_an_empty_operation_has_zero_money(self, ops):
        body = await closing(ops, await make_operation(ops))
        assert body["totals"]["by_currency"] == [] and body["confirmed"]["base"] == 0


class TestSupportInventory:
    async def test_files_of_the_operation_and_its_children_are_consolidated(self, ops, pilot):
        op = await make_operation(ops)
        expense = await make_expense(pilot, op)
        await attach(ops, op, "manifiesto.pdf", field_key="manifest")
        await attach(ops, expense, "factura.pdf")
        inventory = (await closing(ops, op))["supports"]
        assert sorted(i["ticket_code"] for i in inventory) == sorted([op["code"], expense["code"]])
        assert all(i["filename"] and i["folder"] and i["uploaded_by"] for i in inventory)

    async def test_counts_by_document_type(self, ops, pilot):
        op = await make_operation(ops)
        e1, e2 = await make_expense(pilot, op), await make_expense(pilot, op)
        await attach(ops, e1, "a.pdf")
        await attach(ops, e2, "b.pdf")
        await attach(ops, op, "m.pdf", field_key="manifest")
        by = {x["document_type"]: x["count"] for x in (await closing(ops, op))["supports_by_type"]}
        assert by["comprobante"] == 2 and by["manifiesto"] == 1

    async def test_files_of_another_operation_are_not_mixed(self, ops, pilot):
        a, b = await make_operation(ops), await make_operation(ops)
        await attach(ops, await make_expense(pilot, b), "x.pdf")
        assert (await closing(ops, a))["supports"] == []

    async def test_a_removed_file_leaves_the_inventory(self, ops, pilot):
        op = await make_operation(ops)
        expense = await make_expense(pilot, op)
        await attach(ops, expense, "x.pdf")
        file = (await files_of(ops, expense))[0]
        r = await ops.delete(f"{API}/tickets/{expense['id']}/attachments/{file['id']}/")
        assert r.status_code == 200, r.text
        assert (await closing(ops, op))["supports"] == []

    async def test_inventory_never_carries_download_links_or_bytes(self, ops, pilot):
        op = await make_operation(ops)
        await attach(ops, await make_expense(pilot, op), "x.pdf")
        text = (await ops.get(closing_url(op))).text
        assert "data:" not in text and "http" not in text


class TestBlockers:
    async def test_unresolved_child_and_pending_steps_are_listed(self, ops):
        op = await make_operation(ops)
        report = (await children(ops, op, type_code="technical_report"))[0]
        body = await closing(ops, op)
        assert any(
            b["kind"] == "unresolved_child" and b["ticket_code"] == report["code"]
            for b in body["blockers"]
        )
        assert any(
            b["kind"] == "pending_step" and b["step_code"] == "planning" for b in body["blockers"]
        )
        assert any(
            b["kind"] == "pending_step" and b["step_code"] == "requirements"
            for b in body["blockers"]
        )
        assert body["ready"] is False

    async def test_an_expense_without_support_blocks_and_points_at_it(self, ops, pilot):
        op = await ready_operation(ops)
        expense = await make_expense(pilot, op)
        body = await closing(ops, op)
        assert any(
            b["kind"] == "expense_without_support" and b["ticket_id"] == expense["id"]
            for b in body["blockers"]
        )
        assert body["ready"] is False

    async def test_a_read_but_unvalidated_receipt_blocks(self, ops, pilot):
        from tests.e2e.attachments_support import readable_png

        op = await ready_operation(ops)
        expense = await make_expense(pilot, op)
        await attach(ops, expense, "recibo.png", content=readable_png())
        body = await closing(ops, op)
        assert any(b["kind"] == "receipt_awaiting_validation" for b in body["blockers"])
        assert body["ready"] is False

    async def test_only_the_signature_left_means_ready(self, ops, pilot, general, accounting):
        op = await ready_operation(ops)
        expense = await with_support(pilot, op)
        await record_payment(accounting, expense)
        assert (await decide(accounting, expense, "verify")).status_code == 201
        body = await closing(general, op)
        assert [b["step_code"] for b in body["blockers"]] == list(SIGNING_STEPS)
        assert {b["kind"] for b in body["blockers"]} == {"signature"}
        assert [b["role_name"] for b in body["blockers"]] == [
            "Piloto",
            "Mantenimiento",
            "Coordinación AVSEC",
            "Gerencia General",
        ]
        assert body["ready"] is True

    async def test_signing_clears_the_last_blockers(self, ops):
        op = await ready_operation(ops)
        assert (await sign(ops, op)).status_code == 201
        body = await closing(ops, op)
        assert body["blockers"] == [] and body["ready"] is True

    async def test_each_signature_clears_only_its_own_blocker(self, ops, general):
        op = await ready_operation(ops)
        await sign_step(ops, op, "sign_maintenance")
        left = [b["step_code"] for b in (await closing(general, op))["blockers"]]
        assert left == ["sign_captain", "sign_avsec", "sign_general"]

    async def test_a_rejected_expense_needs_no_support(self, ops, pilot, accounting):
        op = await ready_operation(ops)
        expense = await make_expense(pilot, op)
        assert (await patch(accounting, expense, status_code="rejected")).status_code == 200
        assert not any(
            b["kind"] == "expense_without_support" for b in (await closing(ops, op))["blockers"]
        )

    async def test_blockers_are_precise_one_entry_per_expense(self, ops, pilot):
        op = await ready_operation(ops)
        a, b = await make_expense(pilot, op), await make_expense(pilot, op)
        ids = [
            x["ticket_id"]
            for x in (await closing(ops, op))["blockers"]
            if x["kind"] == "expense_without_support"
        ]
        assert sorted(ids) == sorted([a["id"], b["id"]])


class TestSigners:
    async def test_lists_the_four_signatures_in_order(self, ops):
        plain = (await closing(ops, await make_operation(ops)))["signers"]
        assert [x["step_code"] for x in plain] == [
            "sign_captain",
            "sign_maintenance",
            "sign_general",
        ]
        signers = (await closing(ops, await ready_operation(ops)))["signers"]
        assert [x["step_code"] for x in signers] == list(SIGNING_STEPS)
        assert [x["role_name"] for x in signers] == [
            "Piloto",
            "Mantenimiento",
            "Coordinación AVSEC",
            "Gerencia General",
        ]
        assert all(x["required"] is True and x["signed"] is False for x in signers)
        assert all(x["signed_by_name"] is None and x["signed_at"] is None for x in signers)
        assert "signer" not in (await closing(ops, await make_operation(ops)))

    async def test_reports_whether_the_user_has_a_signature(self, ops):
        op = await make_operation(ops)
        await set_signature(ops, "")
        assert all(x["has_signature"] is False for x in (await closing(ops, op))["signers"])
        await set_signature(ops)
        assert all(x["has_signature"] is True for x in (await closing(ops, op))["signers"])

    async def test_each_role_can_sign_only_its_own_step(
        self, ops, admin, pilot, maintenance, avsec, general
    ):
        op = await ready_operation(ops)

        def can(body):
            return [x["step_code"] for x in body["signers"] if x["can_sign"]]

        assert can(await closing(pilot, op)) == ["sign_captain"]
        assert can(await closing(maintenance, op)) == ["sign_maintenance"]
        assert can(await closing(avsec, op)) == ["sign_avsec"]
        assert can(await closing(general, op)) == ["sign_general"]
        # El piloto firma la suya. Administración no firma ninguna.
        assert can(await closing(admin, op)) == []

    async def test_a_signed_step_names_who_signed_and_stops_being_signable(self, ops, pilot):
        op = await make_operation(ops)
        await sign_step(ops, op, "sign_captain")
        first = (await closing(pilot, op))["signers"][0]
        assert first["signed"] is True
        assert first["signed_by_name"] == "Cap. Rodríguez" and first["signed_at"]
        assert first["can_sign"] is False

    async def test_signing_without_a_stored_signature_does_not_count_as_signed(self, ops):
        op = await ready_operation(ops)
        signer = await signer_of(ops, "sign_avsec", with_signature=False)
        assert (await decide(signer, op, "sign_avsec")).status_code == 201
        entry = next(
            x for x in (await closing(ops, op))["signers"] if x["step_code"] == "sign_avsec"
        )
        assert entry["signed"] is False

    async def test_the_summary_never_exposes_the_users_signature_image(self, ops):
        await set_signature(ops)
        op = await make_operation(ops)
        assert "data:image" not in (await ops.get(closing_url(op))).text

    async def test_an_open_stamp_is_absent_and_a_closed_one_has_no_signer_to_act(
        self, ops, accounting
    ):
        op = await ready_operation(ops)
        assert (await closing(ops, op))["stamp"] is None
        await sign(ops, op)
        from tests.e2e.closing_support import close_operation

        assert (await close_operation(ops, op)).status_code == 200
        body = await closing(ops, op)
        assert body["stamp"] is None
        assert (await closing(accounting, op))["stamp"] is not None
        assert not any(x["can_sign"] for x in body["signers"])
        assert all(x["signed"] for x in body["signers"])
