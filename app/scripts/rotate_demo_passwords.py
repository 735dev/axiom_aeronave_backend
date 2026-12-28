"""Replace the published demo password: `python -m app.scripts.rotate_demo_passwords`.

Every account that still opens with the seed password, active or not, gets its own temporary
one, must change it at the next login and loses its open sessions. Accounts with a password of
their own are not touched, so it can be repeated.

Prints `email password` once and only here: send the output to a private file.
"""

from __future__ import annotations

import asyncio
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import database
from app.config.audit import AuditAction, AuditEntity
from app.config.security import hash_password, verify_password
from app.models.access import AppUser
from app.repositories.audit_trail import AuditEntry, AuditEventRepository
from app.repositories.user import UserRepository
from app.scripts.init import DEMO_PASSWORD
from app.utils.audit_context import SYSTEM_ACTOR, without_audit
from app.utils.passwords import generate_temporary_password


async def rotate(session: AsyncSession) -> list[tuple[str, str]]:
    users = UserRepository(session)
    rows = (await session.execute(select(AppUser).order_by(AppUser.email))).scalars().unique()
    changed: list[tuple[str, str]] = []
    with without_audit():
        for user in rows.all():
            if not verify_password(DEMO_PASSWORD, user.password_hash):
                continue
            temporary = generate_temporary_password()
            await users.set_password(user, hash_password(temporary), must_change=True)
            await users.revoke_tokens(user.id)
            changed.append((user.email, temporary))
    if changed:
        await AuditEventRepository(session).append(
            AuditEntry(
                action=AuditAction.UPDATE,
                entity=AuditEntity.USER,
                entity_id="demo-passwords",
                entity_label="Claves de ejemplo",
                summary=f"Se reemplazó la clave de ejemplo de {len(changed)} cuenta(s)",
                actor=SYSTEM_ACTOR,
            )
        )
    return changed


async def main() -> None:
    async with database.AsyncSessionFactory() as session:
        changed = await rotate(session)
        await session.commit()
    await database.close_db()
    for email, password in changed:
        print(email, password)
    print(f"{len(changed)} cuenta(s) cambiadas", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
