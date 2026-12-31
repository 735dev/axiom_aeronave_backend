"""`python -m app.scripts.apply_expense_forecast` upgrades an EXISTING database, once."""

from tests.integration.test_answers_28dic_upgrade import run, scratch  # noqa: F401

FIELDS = (
    "SELECT t.code || '.' || f.key FROM ticket_type_field f "
    "JOIN ticket_type t ON t.id = f.type_id WHERE t.code IN ('operation', 'expense') "
    "ORDER BY t.code, f.sort_order"
)
NEW = ("tow_unit_price", "catering_amount", "leg")


async def test_the_script_adds_the_three_fields_and_nothing_else(scratch):  # noqa: F811
    seeded = [row[0] for row in await scratch.fetch(FIELDS)]
    await scratch.execute("DELETE FROM ticket_type_field WHERE key = ANY($1::text[])", list(NEW))
    await scratch.execute("UPDATE ticket_type_field SET help = NULL WHERE key = 'expense_date'")
    before = [row[0] for row in await scratch.fetch(FIELDS)]
    assert len(before) == len(seeded) - 3

    first = run("-m", "app.scripts.apply_expense_forecast")
    assert first.returncode == 0, first.stdout + first.stderr
    after = [row[0] for row in await scratch.fetch(FIELDS)]
    assert [key for key in after if key.split(".")[1] not in NEW] == before
    assert sorted(after) == sorted(seeded)
    assert after.index("operation.tow_unit_price") == after.index("operation.tow_count") + 1

    helped = "SELECT help FROM ticket_type_field WHERE key = 'expense_date'"
    assert "2 días después" in await scratch.fetchval(helped)

    second = run("-m", "app.scripts.apply_expense_forecast")
    assert "already applied" in second.stdout, second.stdout + second.stderr
