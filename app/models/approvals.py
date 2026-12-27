"""Approval requests and the notifications they cause."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

ApprovalStatus = Literal["pending_approval", "approved", "rejected", "cancelled", "done"]
APPROVAL_STATUSES: tuple[str, ...] = ("pending_approval", "approved", "rejected", "cancelled", "done")
# A request is open until it is rejected, cancelled or carried out.
OPEN_STATUSES: tuple[str, ...] = ("pending_approval", "approved")


class ApprovalEvent(BaseModel):
    event: str
    actor: str
    note: str = ""
    created_at: str


class Approval(BaseModel):
    id: int
    analysis_id: str
    customer_id: str
    customer_name: str = ""
    title: str
    body: str
    status: ApprovalStatus
    requested_by: str = ""
    created_at: str
    decided_by: str | None = None
    decided_at: str | None = None
    decision_note: str = ""
    completed_by: str | None = None
    completed_at: str | None = None
    completion_note: str = ""
    events: list[ApprovalEvent] = Field(default_factory=list)
    # What the person asking may do with this request right now.
    can_decide: bool = False
    can_cancel: bool = False
    can_complete: bool = False
    # Why they may not decide it, when that needs explaining.
    decide_blocked_reason: str = ""


class ApprovalNote(BaseModel):
    note: str = Field(default="", max_length=2_000)

    @field_validator("note", mode="before")
    @classmethod
    def _strip(cls, value: str | None) -> str:
        return (value or "").strip()


class ApprovalPolicy(BaseModel):
    approver_role: str
    allow_self: bool


class Notification(BaseModel):
    id: int
    recipient: str
    kind: str
    title: str
    body: str = ""
    ticket_id: int | None = None
    ticket_status: str | None = None
    customer_id: str = ""
    created_at: str
    read_at: str | None = None


class Delivery(BaseModel):
    id: int
    ticket_id: int | None = None
    event: str
    message: str
    status: str
    error: str = ""
    created_at: str
    finished_at: str | None = None
