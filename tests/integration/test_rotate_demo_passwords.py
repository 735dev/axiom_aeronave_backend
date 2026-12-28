"""`python -m app.scripts.rotate_demo_passwords` on a scratch database, as a real process."""

import os
import subprocess
import sys

import asyncpg
import pytest

from app.config.security import hash_password, verify_password
from tests.integration.conftest import ROOT, TEST_DB_URL

SCRATCH = "aero_rotate_demo_it"
ADMIN_DSN = TEST_DB_URL.replace("postgresql+asyncpg://", "postgresql://").rsplit("/", 1)[0]
SCRATCH_URL = f"{TEST_DB_URL.rsplit('/', 1)[0]}/{SCRATCH}"


def run(*args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": SCRATCH_URL, "MIGRATION_DATABASE_URL": SCRATCH_URL}
    done = subprocess.run(
        [sys.executable, "-m", *args], cwd=ROOT, env=env, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return done


@pytest.fixture
async def scratch():
    admin = await asyncpg.connect(f"{ADMIN_DSN}/postgres")
    try:
        await admin.execute(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)')
        await admin.execute(f'CREATE DATABASE "{SCRATCH}"')
        run("alembic", "upgrade", "head")
        run("app.scripts.init")
        conn = await asyncpg.connect(f"{ADMIN_DSN}/{SCRATCH}")
        try:
            yield conn
        finally:
            await conn.close()
    finally:
        await admin.execute(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)')
        await admin.close()


async def test_only_the_accounts_with_the_demo_password_change(scratch):
    await scratch.execute(
        "UPDATE app_user SET password_hash = $1 WHERE email = 'admin@transvalor.com'",
        hash_password("una-clave-propia"),
    )
    total = await scratch.fetchval("SELECT count(*) FROM app_user")

    lines = run("app.scripts.rotate_demo_passwords").stdout.splitlines()
    issued = dict(line.split(" ") for line in lines)
    assert len(issued) == total - 1 and "admin@transvalor.com" not in issued
    assert len(set(issued.values())) == len(issued)

    rows = await scratch.fetch(
        "SELECT email, password_hash, must_change_password, tokens_valid_after FROM app_user"
    )
    for row in rows:
        assert not verify_password("demo1234", row["password_hash"])
        if row["email"] in issued:
            assert verify_password(issued[row["email"]], row["password_hash"])
            assert row["must_change_password"] and row["tokens_valid_after"] is not None

    # Repeating it, and the start-up seed, leave everything as it is.
    assert run("app.scripts.rotate_demo_passwords").stdout == ""
    run("app.scripts.init")
    after = await scratch.fetch("SELECT email, password_hash FROM app_user")
    assert {r["email"]: r["password_hash"] for r in after} == {
        r["email"]: r["password_hash"] for r in rows
    }
