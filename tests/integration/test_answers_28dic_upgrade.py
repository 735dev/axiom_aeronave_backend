"""`python -m app.scripts.apply_answers_28dic` upgrades an EXISTING database, twice."""

import os
import subprocess
import sys

import asyncpg
import pytest

from tests.integration.conftest import ROOT, TEST_DB_URL

SCRATCH = "aero_answers_28dic_upgrade_it"
ADMIN_DSN = TEST_DB_URL.replace("postgresql+asyncpg://", "postgresql://").rsplit("/", 1)[0]
SCRATCH_DSN = f"{ADMIN_DSN}/{SCRATCH}"
SCRATCH_URL = f"{TEST_DB_URL.rsplit('/', 1)[0]}/{SCRATCH}"
GRANTS_SQL = (
    "SELECT count(*) FROM role_permission rp JOIN role r ON r.id = rp.role_id "
    "JOIN permission p ON p.id = rp.permission_id WHERE (r.code, p.code) IN "
    "(('admin', 'catalogs.suppliers.manage'), ('maintenance', 'tickets.create.hangar_incident'))"
)
HELP_SQL = (
    "SELECT f.help FROM ticket_type_field f JOIN ticket_type t ON t.id = f.type_id "
    "WHERE t.code = 'operation' AND f.key = 'service_type'"
)


def run(*args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": SCRATCH_URL, "MIGRATION_DATABASE_URL": SCRATCH_URL}
    return subprocess.run(
        [sys.executable, *args], cwd=ROOT, env=env, capture_output=True, text=True
    )


@pytest.fixture
async def scratch():
    admin = await asyncpg.connect(f"{ADMIN_DSN}/postgres")
    try:
        await admin.execute(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)')
        await admin.execute(f'CREATE DATABASE "{SCRATCH}"')
        for args in (["-m", "alembic", "upgrade", "head"], ["-m", "app.scripts.init"]):
            done = run(*args)
            assert done.returncode == 0, done.stdout + done.stderr
        conn = await asyncpg.connect(SCRATCH_DSN)
        try:
            yield conn
        finally:
            await conn.close()
    finally:
        await admin.execute(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)')
        await admin.close()


async def test_the_script_grants_and_rewrites_the_help_once(scratch):
    assert await scratch.fetchval(GRANTS_SQL) == 2
    await scratch.execute(
        "DELETE FROM role_permission WHERE permission_id IN (SELECT id FROM permission "
        "WHERE code IN ('catalogs.suppliers.manage', 'tickets.create.hangar_incident'))"
    )
    await scratch.execute("DELETE FROM permission WHERE code = 'catalogs.suppliers.manage'")
    await scratch.execute(
        "UPDATE ticket_type_field SET help = 'Personas no va con carga ni con carga y correo. Fin.'"
        " WHERE key = 'service_type'"
    )
    others = await scratch.fetchval("SELECT count(*) FROM role_permission")

    first = run("-m", "app.scripts.apply_answers_28dic")
    assert first.returncode == 0, first.stdout + first.stderr
    assert await scratch.fetchval(GRANTS_SQL) == 2
    text = await scratch.fetchval(HELP_SQL)
    assert text.startswith("En RAV 91 pueden ir personas y carga juntas") and text.endswith("Fin.")
    after = await scratch.fetchval("SELECT count(*) FROM role_permission")
    assert after >= others + 2

    second = run("-m", "app.scripts.apply_answers_28dic")
    assert "already applied" in second.stdout, second.stdout + second.stderr
    assert await scratch.fetchval("SELECT count(*) FROM role_permission") == after
