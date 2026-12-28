"""Rules of the signed closing over an expedient (an operation and its work). Pure: the
repository loads the tickets, nothing here reads the database."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.config.attachments import OPERATION_RECEIPT_CONCEPTS
from app.config.closing import (
    CLOSE_AWAITING_MESSAGE,
    CLOSE_MISSING_SIGNATURES,
    CLOSE_NO_SUPPORT_MESSAGE,
    CLOSE_UNSIGNED_IMAGE,
    NO_RESPONSIBLE_ROLE,
    NO_ROLE_LABEL,
    BlockerKind,
)
from app.config.tickets import DecisionValue
from app.models.ticket import Ticket
from app.utils.fixed_expenses import marked
from app.utils.preflight import clearance_granted, preflight_problem, preflight_required


@dataclass
class Blocker:
    kind: BlockerKind
    ticket_id: UUID
    ticket_code: str
    detail: str | None = None
    step_code: str | None = None
    role_name: str | None = None


@dataclass
class RoleProgress:
    role_id: UUID | None
    role_name: str
    done: int = 0
    total: int = 0
    pending: list[str] = field(default_factory=list)


def counts_as_committed(ticket: Ticket) -> bool:
    return ticket.status.counts_as_committed


def role_progress(members: list[Ticket]) -> list[RoleProgress]:
    """Progress counts the steps that apply to this operation and its work."""
    groups: dict[Any, RoleProgress] = {}
    for ticket in members:
        done = {d.step_code for d in ticket.decisions}
        signed = {step.code for step in applicable_signing_steps(ticket)}
        root = getattr(ticket.type, "is_root", False)
        expense = getattr(ticket.type, "code", None) == "expense"
        payload = getattr(ticket, "payload", None) or {}
        for step in ticket.type.steps:
            preflight_pending = step.code == "preflight" and preflight_required(
                payload, ticket.decisions
            )
            if preflight_pending and preflight_problem(payload, ticket.decisions):
                done.discard(step.code)
            clearance_pending = step.code == "preflight_clearance" and bool(
                payload.get("preflight_findings")
            )
            if clearance_pending and not clearance_granted(payload, ticket.decisions):
                done.discard(step.code)
            if root and step.requires_signature and step.code not in signed:
                continue
            if ticket.status.is_final and step.code not in done and not expense:
                continue
            if (
                not step.required
                and not (preflight_pending or clearance_pending)
                and step.code not in done
                and step.code not in signed
                and not expense
            ):
                continue
            group = groups.setdefault(
                step.role_id,
                RoleProgress(step.role_id, getattr(step, "role_name", None) or NO_RESPONSIBLE_ROLE),
            )
            group.total += 1
            if step.code in done or (expense and ticket.status.is_final):
                group.done += 1
            else:
                group.pending.append(f"{ticket.code} · {step.name}")
    return list(groups.values())


def own_duties(
    progress: list[RoleProgress],
    found: list[Blocker],
    members: list[Ticket],
    role_id: UUID,
) -> tuple[list[RoleProgress], list[Blocker]]:
    """Only what falls to `role_id`: its progress row and the blockers it must clear.

    A step blocker belongs to the step's role. Financial documents and missing expenses
    belong to Rendición. Other blockers follow the ticket assignee. The closing act
    still checks the whole list."""
    by_id = {ticket.id: ticket for ticket in members}

    def owner(blocker: Blocker) -> UUID | None:
        ticket = by_id.get(blocker.ticket_id)
        if ticket is None:
            return None
        step_code = blocker.step_code
        if blocker.kind in (BlockerKind.MISSING_EXPENSE, BlockerKind.UNASSIGNED_RECEIPT):
            step_code = "administration"
        if step_code:
            step = next((s for s in ticket.type.steps if s.code == step_code), None)
            return step.role_id if step is not None else None
        return ticket.assigned_role_id

    return (
        [row for row in progress if row.role_id == role_id],
        [blocker for blocker in found if owner(blocker) == role_id],
    )


def expense_requires_receipt(payload: dict[str, Any]) -> bool:
    return payload.get("concept") != "towing" and payload.get("source") != "fixed"


def needs_support(ticket: Ticket) -> bool:
    """An expense-like child: it carries money and its type has a file field."""
    return (
        expense_requires_receipt(getattr(ticket, "payload", None) or {})
        and ticket.amount is not None
        and any(f.type == "file" for f in ticket.type.fields)
    )


AVSEC_SIGNATURE = "sign_avsec"
FBO_FLAG = "fbo_processed"


def applicable_signing_steps(root: Ticket) -> list[Any]:
    """AVSEC signs only when the flight goes through an FBO. The station step stays optional."""
    steps = list(root.type.signing_steps)
    payload = getattr(root, "payload", None) or {}
    if payload.get(FBO_FLAG) is True and payload.get("fbo_name"):
        return steps
    return [step for step in steps if step.code != AVSEC_SIGNATURE]


def blockers(
    root: Ticket,
    children: list[Ticket],
    support_counts: dict[UUID, int],
    awaiting: list[tuple[UUID, str, str]],
) -> list[Blocker]:
    """What keeps the expedient from closing. The screen and the closing act share this
    list: if they diverged the screen would say "ready" and the server would say no.

    `awaiting` holds (ticket_id, ticket_code, name) of readings nobody validated yet."""
    found: list[Blocker] = []
    done = {d.step_code for d in root.decisions}
    signed = signed_step_codes(root)
    demanded = {step.code for step in applicable_signing_steps(root)}
    for step in root.type.steps:
        if step.requires_signature:
            if step.code not in demanded:
                continue
            if step.code not in signed:
                found.append(
                    Blocker(
                        BlockerKind.SIGNATURE,
                        root.id,
                        root.code,
                        step.name,
                        step_code=step.code,
                        role_name=role_label(step),
                    )
                )
        elif (
            step.code == "preflight_clearance"
            and (getattr(root, "payload", None) or {}).get("preflight_findings")
            and not clearance_granted(root.payload, root.decisions)
        ):
            found.append(
                Blocker(
                    BlockerKind.PENDING_STEP, root.id, root.code, step.name, step_code=step.code
                )
            )
        elif (
            step.code == "preflight"
            and preflight_required(getattr(root, "payload", None) or {}, root.decisions)
            and preflight_problem(getattr(root, "payload", None) or {}, root.decisions)
        ):
            found.append(
                Blocker(
                    BlockerKind.PENDING_STEP, root.id, root.code, step.name, step_code=step.code
                )
            )
        elif step.required and step.code not in done:
            found.append(
                Blocker(
                    BlockerKind.PENDING_STEP, root.id, root.code, step.name, step_code=step.code
                )
            )
    for child in children:
        if not child.status.is_final and (
            child.type.blocks_parent_close or getattr(child.type, "code", None) == "expense"
        ):
            found.append(Blocker(BlockerKind.UNRESOLVED_CHILD, child.id, child.code))
    for child in children:
        if (
            needs_support(child)
            and counts_as_committed(child)
            and support_counts.get(child.id, 0) == 0
        ):
            found.append(Blocker(BlockerKind.EXPENSE_WITHOUT_SUPPORT, child.id, child.code))
    concepts = {
        (getattr(child, "payload", None) or {}).get("concept")
        for child in children
        if getattr(child.type, "code", None) == "expense" and counts_as_committed(child)
    }
    planned = getattr(root, "payload", None) or {}
    expected = (
        ("dosa_noted", "dosa", "DOSA"),
        ("departure_fee_noted", "departure_tax", "Tasa de salida"),
        ("fuel_requested", "fuel", "Combustible"),
        ("international_expenses", "international", "Gastos internacionales"),
    )
    for flag, concept, label in expected:
        if marked(planned.get(flag), False) and concept not in concepts:
            found.append(Blocker(BlockerKind.MISSING_EXPENSE, root.id, root.code, label))
    linked_documents = {
        file.document_id
        for child in children
        if getattr(child.type, "code", None) == "expense" and counts_as_committed(child)
        for file in getattr(child, "attachments", [])
    }
    for file in getattr(root, "attachments", []):
        if (
            file.document_type in OPERATION_RECEIPT_CONCEPTS
            and file.document_id not in linked_documents
        ):
            found.append(Blocker(BlockerKind.UNASSIGNED_RECEIPT, root.id, root.code, file.name))
    for ticket_id, code, name in awaiting:
        found.append(Blocker(BlockerKind.RECEIPT_AWAITING_VALIDATION, ticket_id, code, name))
    return found


def is_ready(found: list[Blocker]) -> bool:
    """Ready to sign: only signatures are missing (signing is the act that closes)."""
    return all(b.kind == BlockerKind.SIGNATURE for b in found)


def hard_block_message(found: list[Blocker], skip: frozenset[BlockerKind]) -> str | None:
    """Text for the 422 naming the offending tickets, or None when nothing blocks."""
    hard = [b for b in found if b.kind not in skip]
    no_support = [b for b in hard if b.kind == BlockerKind.EXPENSE_WITHOUT_SUPPORT]
    if no_support:
        return CLOSE_NO_SUPPORT_MESSAGE.format(codes=", ".join(b.ticket_code for b in no_support))
    missing = [b for b in hard if b.kind == BlockerKind.MISSING_EXPENSE]
    if missing:
        return (
            "Registra los gastos pendientes de la operación: "
            + ", ".join(b.detail or b.ticket_code for b in missing)
            + "."
        )
    unassigned = [b for b in hard if b.kind == BlockerKind.UNASSIGNED_RECEIPT]
    if unassigned:
        names = ", ".join(b.detail or b.ticket_code for b in unassigned)
        return f"Asocia los comprobantes de la operación a sus gastos: {names}."
    awaiting = [b for b in hard if b.kind == BlockerKind.RECEIPT_AWAITING_VALIDATION]
    if awaiting:
        codes = ", ".join(dict.fromkeys(b.ticket_code for b in awaiting))
        return CLOSE_AWAITING_MESSAGE.format(codes=codes)
    return None


def role_label(step: Any) -> str:
    return getattr(step, "role_name", None) or NO_ROLE_LABEL


def signed_step_codes(root: Ticket) -> set[str]:
    """Signing steps with a fulfilled, signed decision."""
    wanted = {s.code for s in root.type.signing_steps}
    return {
        d.step_code
        for d in root.decisions
        if d.step_code in wanted and d.decision == DecisionValue.DONE.value and d.signed
    }


def signature_problem(root: Ticket) -> str | None:
    """Why the signatures cannot seal the closing, or None. Types without signing steps
    close without one."""
    steps = applicable_signing_steps(root)
    if not steps:
        return None
    by_step = {d.step_code: d for d in root.decisions}
    missing: list[str] = []
    unsigned: list[str] = []
    for step in steps:
        decision = by_step.get(step.code)
        if decision is None or decision.decision != DecisionValue.DONE.value:
            missing.append(role_label(step))
        elif not decision.signed:
            unsigned.append(role_label(step))
    if missing:
        return CLOSE_MISSING_SIGNATURES.format(roles=", ".join(dict.fromkeys(missing)))
    if unsigned:
        return CLOSE_UNSIGNED_IMAGE.format(roles=", ".join(dict.fromkeys(unsigned)))
    return None
