"""Each role sees only its own duties in the closing summary (app.utils.closing.own_duties)."""

from types import SimpleNamespace
from uuid import uuid4

from app.config.closing import BlockerKind
from app.utils import closing as rules

PILOT, MAINTENANCE, ADMIN = uuid4(), uuid4(), uuid4()


def ticket(steps, *, assigned=None):
    return SimpleNamespace(
        id=uuid4(),
        code="TK",
        assigned_role_id=assigned,
        type=SimpleNamespace(steps=[SimpleNamespace(code=c, role_id=r) for c, r in steps]),
    )


ROOT = ticket(
    [("planning", PILOT), ("maintenance", MAINTENANCE), ("administration", ADMIN)], assigned=PILOT
)
CHILD = ticket([("diagnosis", MAINTENANCE)], assigned=MAINTENANCE)
PROGRESS = [rules.RoleProgress(PILOT, "Piloto"), rules.RoleProgress(MAINTENANCE, "Mantenimiento")]
BLOCKERS = [
    rules.Blocker(BlockerKind.PENDING_STEP, ROOT.id, "OP", "Planificación", step_code="planning"),
    rules.Blocker(BlockerKind.PENDING_STEP, ROOT.id, "OP", "Mant.", step_code="maintenance"),
    rules.Blocker(BlockerKind.UNRESOLVED_CHILD, CHILD.id, "TK"),
    rules.Blocker(BlockerKind.MISSING_EXPENSE, ROOT.id, "OP", "DOSA"),
    rules.Blocker(BlockerKind.UNASSIGNED_RECEIPT, ROOT.id, "OP", "recibo.pdf"),
]


def test_the_pilot_keeps_only_its_row_and_its_blockers():
    progress, found = rules.own_duties(PROGRESS, BLOCKERS, [ROOT, CHILD], PILOT)
    assert [r.role_name for r in progress] == ["Piloto"]
    assert [b.detail for b in found] == ["Planificación"]


def test_a_step_blocker_follows_the_step_role_not_the_ticket_assignee():
    _, found = rules.own_duties(PROGRESS, BLOCKERS, [ROOT, CHILD], MAINTENANCE)
    assert [b.detail for b in found] == ["Mant.", None]
    assert found[1].ticket_id == CHILD.id


def test_a_role_with_no_duties_sees_nothing():
    progress, found = rules.own_duties(PROGRESS, BLOCKERS, [ROOT, CHILD], uuid4())
    assert progress == [] and found == []


def test_a_blocker_on_an_unknown_ticket_is_hidden():
    stray = rules.Blocker(BlockerKind.UNRESOLVED_CHILD, uuid4(), "X")
    assert rules.own_duties([], [stray], [ROOT], PILOT)[1] == []


def test_the_financial_blockers_belong_to_administration():
    _, found = rules.own_duties(PROGRESS, BLOCKERS, [ROOT, CHILD], ADMIN)
    assert [b.kind for b in found] == [BlockerKind.MISSING_EXPENSE, BlockerKind.UNASSIGNED_RECEIPT]
