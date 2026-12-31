from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.config.attachments import can_view_attachment
from app.config.tickets import (
    AUTH_NOTE_MAX,
    COMMENT_MAX,
    MAX_RELATIONS,
    OBSERVATION_MAX,
    PERM_CLOSING_VIEW_ALL,
    TITLE_MAX,
    Confidence,
    DecisionValue,
    RelationKind,
)
from app.schemas.attachment import AttachmentRead
from app.utils.crew_link import shares_operational_step
from app.schemas.closing import ClosingStampRead
from app.schemas.common import OptionalText, RequestModel
from app.schemas.passenger import PassengerBody
from app.schemas.reading import ExtractedFieldRead, ExtractionRead  # noqa: F401
from app.utils.ticket_payload import visible_payload


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class RelationBody(RequestModel):
    kind: RelationKind
    code: str = Field(min_length=1, max_length=60)
    label: OptionalText = Field(default=None, max_length=200)


class TicketCreate(RequestModel):
    """What a client may set. Status, code, money, closing and rule results are the
    server's: they are not in this schema, so they cannot be forged."""

    type_code: str = Field(min_length=1, max_length=60)
    title: OptionalText = Field(default=None, max_length=TITLE_MAX)
    parent_id: UUID | None = None
    assigned_role_id: UUID | None = None
    assigned_user_id: UUID | None = None
    due_at: datetime | None = None
    relations: list[RelationBody] = Field(default_factory=list, max_length=MAX_RELATIONS)
    payload: dict[str, Any] = Field(default_factory=dict)
    client_id: UUID | None = None
    passengers: list[PassengerBody] = Field(default_factory=list)

    _due = field_validator("due_at")(_aware)


class TicketUpdate(RequestModel):
    status_code: str | None = Field(default=None, min_length=1, max_length=60)
    title: str | None = Field(default=None, min_length=1, max_length=TITLE_MAX)
    payload: dict[str, Any] | None = None
    comment: str | None = Field(default=None, min_length=1, max_length=COMMENT_MAX)
    assigned_role_id: UUID | None = None
    assigned_user_id: UUID | None = None
    due_at: datetime | None = None
    relations: list[RelationBody] | None = Field(default=None, max_length=MAX_RELATIONS)
    client_id: UUID | None = None

    _due = field_validator("due_at")(_aware)


class DecisionCreate(RequestModel):
    step_code: str = Field(min_length=1, max_length=60)
    decision: DecisionValue = DecisionValue.DONE
    observation: OptionalText = Field(default=None, max_length=OBSERVATION_MAX)


class AuthorizeBody(RequestModel):
    note: OptionalText = Field(default=None, max_length=AUTH_NOTE_MAX)


class ExtractedFieldBody(RequestModel):
    key: str = Field(min_length=1, max_length=60)
    value: str | int | float
    confidence: Confidence = Confidence.HIGH


class ExtractionCreate(RequestModel):
    fields: list[ExtractedFieldBody] = Field(min_length=1, max_length=50)


class ApprovedFieldBody(RequestModel):
    key: str = Field(min_length=1, max_length=60)
    value: str | int | float


class ExtractionValidate(RequestModel):
    fields: list[ApprovedFieldBody] = Field(default_factory=list, max_length=50)
    confirmed: list[str] = Field(default_factory=list, max_length=50)


class MoneyRead(BaseModel):
    amount: float
    currency: str
    currency_name: str | None = None
    rate: float
    amount_base: float
    base_currency: str
    rated_at: datetime
    rate_source: str


class DecisionRead(BaseModel):
    id: UUID
    step_code: str
    step_name: str
    decision: str
    observation: str | None = None
    decided_by: str
    decided_at: datetime
    signed: bool = False

    model_config = ConfigDict(from_attributes=True)


class CommentRead(BaseModel):
    id: UUID
    author: str
    body: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RelationRead(BaseModel):
    id: str
    kind: str
    code: str
    label: str | None = None


class RuleHitRead(BaseModel):
    rule_id: str
    rule_name: str
    action: str
    message: str
    at: datetime


class AuthorizationRead(BaseModel):
    by: str
    role: str
    at: datetime
    note: str | None = None
    amount_base: float


class AssigneeRead(BaseModel):
    id: UUID
    full_name: str
    role_name: str

    model_config = ConfigDict(from_attributes=True)


class PriceReferenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    amount_base: float
    day: date | None = None


class ForecastLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    concept: str
    quantity: float | None = None
    unit: str | None = None
    unit_price: float | None = None
    amount_base: float | None = None
    registered: int = 0
    state: str
    reference: PriceReferenceRead | None = None


class ExpenseForecastRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    lines: list[ForecastLineRead]
    legs: list[str]
    tow_reference: PriceReferenceRead | None = None
    total_base: float
    missing: list[str]


class TicketRead(BaseModel):
    id: UUID
    code: str
    control_number: str | None = None
    type_code: str
    type_name: str
    type_is_root: bool
    title: str
    status_code: str
    status_name: str
    status_color: str
    status_is_final: bool
    status_counts_as_committed: bool
    parent_id: UUID | None = None
    parent_code: str | None = None
    parent_status_code: str | None = None
    parent_status_name: str | None = None
    assigned_role_id: UUID | None = None
    assigned_role_name: str | None = None
    assigned_user_id: UUID | None = None
    assigned_user_name: str | None = None
    # Only in the detail, for roles that read the whole ticket. None: not evaluated.
    assignee_can_view: bool | None = None
    created_by: str
    created_by_id: UUID | None = None
    created_at: datetime
    updated_at: datetime
    due_at: datetime | None = None
    closed_at: datetime | None = None
    accounting_date: date
    aircraft_code: str | None = None
    client_id: UUID | None = None
    client_name: str | None = None
    client_code: str | None = None
    payload: dict[str, Any] = {}
    money: MoneyRead | None = None
    relations: list[RelationRead] = []
    decisions: list[DecisionRead] = []
    comments: list[CommentRead] = []
    rule_hits: list[RuleHitRead] = []
    authorization: AuthorizationRead | None = None
    closing: ClosingStampRead | None = None
    attachments: int = 0
    files: list[AttachmentRead] = []
    children_count: int = 0

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="before")
    @classmethod
    def _from_ticket(cls, obj: Any, info: ValidationInfo) -> Any:
        if isinstance(obj, dict) or not hasattr(obj, "type"):
            return obj
        ticket_type, status = obj.type, obj.status
        # Without a context nothing restricted is shown: fail closed.
        ctx = info.context or {}
        held = ctx.get("permissions", frozenset())
        sees_full = ctx.get("sees_full_ticket", True)
        role_id = ctx.get("role_id")
        role_code = ctx.get("role_code")
        own_steps = {
            step.code
            for step in ticket_type.steps
            if role_id is not None
            and (
                step.role_id == role_id
                or shares_operational_step(
                    role_code, getattr(step, "role_code", None), signature=step.requires_signature
                )
            )
        }
        technical_only = not sees_full and role_code == "maintenance"
        files = [
            attachment
            for attachment in obj.attachments
            if can_view_attachment(
                attachment,
                held,
                role_code=role_code,
                type_code=ticket_type.code,
                sees_full=sees_full,
            )
        ]
        client_visible = sees_full or "passengers.view" in held
        client = getattr(obj, "client", None) if client_visible else None
        money = None
        if obj.amount is not None and not technical_only:
            money = {
                "amount": obj.amount,
                "currency": obj.currency,
                "currency_name": obj.currency_name,
                "rate": obj.rate,
                "amount_base": obj.amount_base,
                "base_currency": obj.base_currency,
                "rated_at": obj.rated_at,
                "rate_source": obj.rate_source,
            }
        return {
            "id": obj.id,
            "code": obj.code,
            "control_number": obj.control_number,
            "type_code": ticket_type.code,
            "type_name": ticket_type.name,
            "type_is_root": ticket_type.is_root,
            "title": (
                ticket_type.name
                if not client_visible and ticket_type.code == "operation"
                else obj.title
            ),
            "status_code": status.code,
            "status_name": status.name,
            "status_color": status.color,
            "status_is_final": status.is_final,
            "status_counts_as_committed": status.counts_as_committed,
            "parent_id": obj.parent_id,
            "parent_code": obj.parent_code,
            "parent_status_code": obj.parent_status_code,
            "parent_status_name": obj.parent_status_name,
            "assigned_role_id": obj.assigned_role_id,
            "assigned_role_name": obj.assigned_role_name,
            "assigned_user_id": obj.assigned_user_id,
            "assigned_user_name": obj.assigned_user_name,
            "assignee_can_view": getattr(obj, "assignee_can_view", None) if sees_full else None,
            "created_by": obj.created_by_name,
            "created_by_id": obj.created_by_id,
            "created_at": obj.created_at,
            "updated_at": obj.updated_at,
            "due_at": obj.due_at,
            "closed_at": obj.closed_at,
            "accounting_date": obj.accounting_date,
            "aircraft_code": obj.aircraft_code,
            "client_id": obj.client_id if client_visible else None,
            "client_name": client.full_name if client else None,
            "client_code": client.code if client else None,
            "payload": visible_payload(
                obj.payload or {},
                ticket_type.fields,
                held,
                sees_full=sees_full,
                own_steps=own_steps,
                role_code=role_code,
                type_code=ticket_type.code,
            ),
            "money": money,
            "relations": [
                {"id": f"rel-{r['kind']}-{r['code']}", **r}
                for r in (obj.relations or [])
                if not (
                    not sees_full
                    and role_code in {"ground", "maintenance", "avsec"}
                    and r["kind"] == RelationKind.AIRPORT.value
                )
            ],
            "decisions": [
                (
                    DecisionRead.model_validate(decision).model_copy(update={"observation": None})
                    if not sees_full and decision.step_code not in own_steps
                    else decision
                )
                for decision in obj.decisions
            ],
            "comments": obj.comments,
            "rule_hits": [] if technical_only else obj.rule_hits or [],
            "authorization": None if technical_only else obj.authorization,
            "closing": (
                ClosingStampRead.from_record(obj.closing_record)
                if {"reconciliation.view", PERM_CLOSING_VIEW_ALL} <= held
                and getattr(obj, "closing_record", None)
                else None
            ),
            "attachments": len(files),
            "files": [AttachmentRead.model_validate(a) for a in files],
            "children_count": obj.children_count if sees_full else 0,
        }
