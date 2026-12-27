"""Approval requests for retention plans.

A request waits (`pending_approval`) until an approver approves or rejects it, or the person
who asked withdraws it. An approved plan is then carried out and marked `done`. Every step
records who did it and when, and a status only ever moves forward:

    pending_approval -> approved -> done
                     -> rejected
                     -> cancelled
"""

from __future__ import annotations

import sqlite3

from app.core.exceptions import (
    ConflictError,
    CustomerNotFoundError,
    DataValidationError,
    PermissionDeniedError,
    RecordNotFoundError,
)
from app.core.logging import audit_event
from app.models.approvals import OPEN_STATUSES, Approval, ApprovalPolicy
from app.models.crm import User
from app.models.domain import Recommendation
from app.repositories.approval_repository import ApprovalRepository, now
from app.repositories.customer_repository import CustomerRepository
from app.repositories.database import Database
from app.services.memory_service import MemoryService
from app.services.notification_service import NotificationService

VIEWS: dict[str, tuple[str, ...] | None] = {
    "waiting": ("pending_approval",),
    "approved": ("approved",),
    "open": OPEN_STATUSES,
    "closed": ("rejected", "cancelled", "done"),
    "all": None,
}
STATUS_WORDS = {
    "pending_approval": "waiting for a decision",
    "approved": "approved",
    "rejected": "rejected",
    "cancelled": "withdrawn",
    "done": "carried out",
}


class ApprovalService:
    def __init__(
        self,
        database: Database,
        approvals: ApprovalRepository,
        customers: CustomerRepository,
        notifications: NotificationService,
        memory: MemoryService,
        *,
        approver_role: str = "admin",
        allow_self: bool = False,
    ):
        self.database = database
        self.approvals = approvals
        self.customers = customers
        self.notifications = notifications
        self.memory = memory
        self.approver_role = approver_role
        self.allow_self = allow_self

    def policy(self) -> ApprovalPolicy:
        return ApprovalPolicy(approver_role=self.approver_role, allow_self=self.allow_self)

    # ------------------------------------------------------------ asking

    def ensure_can_request(self, customer_id: str) -> None:
        """One request per customer may wait at a time, so approvers never see competing plans."""
        with self.database.connect() as connection:
            pending = self.approvals.pending_for_customer(connection, customer_id)
        if pending is not None:
            raise ConflictError(
                f"Plan #{pending} for {customer_id} is still waiting for a decision. "
                "Decide or withdraw it before sending another."
            )

    def request(
        self,
        analysis_id: str,
        customer_id: str,
        recommendation: Recommendation,
        requested_by: str,
    ) -> int:
        if not self.customers.exists(customer_id):
            raise CustomerNotFoundError(f"Customer {customer_id!r} was not found")
        title = f"Retention plan for {customer_id}"
        body = recommendation.executive_summary + "\n\n" + "\n".join(
            f"{item.priority}. {item.action} (owner: {item.owner})"
            + (" [needs approval]" if item.approval_required else "")
            for item in recommendation.actions
        )
        approvers = [name for name in self.notifications.approvers() if name != requested_by]
        with self.database.connect() as connection:
            pending = self.approvals.pending_for_customer(connection, customer_id)
            if pending is not None:
                raise ConflictError(
                    f"Plan #{pending} for {customer_id} is still waiting for a decision."
                )
            try:
                ticket_id = self.approvals.insert(
                    connection,
                    analysis_id=analysis_id,
                    customer_id=customer_id,
                    title=title,
                    body=body,
                    requested_by=requested_by,
                )
            except sqlite3.IntegrityError as exc:  # two requests at the same moment
                raise ConflictError(
                    f"A plan for {customer_id} is already waiting for a decision."
                ) from exc
            self.approvals.add_event(connection, ticket_id, "requested", requested_by)
            ticket = self.approvals.get(ticket_id, connection)
            assert ticket is not None
            self.notifications.announce(connection, ticket, "requested", requested_by, approvers)
        audit_event(
            "approval_requested", ticket_id=ticket_id, customer_id=customer_id, actor=requested_by
        )
        return ticket_id

    # ----------------------------------------------------------- reading

    def _with_permissions(self, ticket: Approval, user: User) -> Approval:
        if ticket.status == "pending_approval":
            if not user.can(self.approver_role):
                ticket.decide_blocked_reason = f"Deciding needs the {self.approver_role} role."
            elif not self.allow_self and ticket.requested_by == user.username:
                ticket.decide_blocked_reason = (
                    "You asked for this approval, so someone else has to decide it."
                )
            else:
                ticket.can_decide = True
            ticket.can_cancel = ticket.requested_by == user.username or user.role == "admin"
        ticket.can_complete = ticket.status == "approved" and user.can("editor")
        return ticket

    def list(
        self, user: User, *, view: str = "open", customer_id: str | None = None, limit: int = 200
    ) -> list[Approval]:
        if view not in VIEWS:
            raise DataValidationError(f"view must be one of {', '.join(VIEWS)}")
        tickets = self.approvals.list(statuses=VIEWS[view], customer_id=customer_id, limit=limit)
        return [self._with_permissions(ticket, user) for ticket in tickets]

    def get(self, ticket_id: int, user: User) -> Approval:
        ticket = self.approvals.get(ticket_id)
        if ticket is None:
            raise RecordNotFoundError(f"Approval request {ticket_id} was not found")
        return self._with_permissions(ticket, user)

    def counts(self) -> dict[str, int]:
        return {
            "waiting": len(self.approvals.list(statuses=("pending_approval",), limit=10_000)),
            "approved": len(self.approvals.list(statuses=("approved",), limit=10_000)),
        }

    # ---------------------------------------------------------- deciding

    def approve(self, ticket_id: int, user: User, note: str = "") -> Approval:
        ticket = self.get(ticket_id, user)
        self._require_decider(ticket, user)
        return self._move(
            ticket, user, "approved", "approved", note,
            {"decided_by": user.username, "decided_at": now(), "decision_note": note},
        )

    def reject(self, ticket_id: int, user: User, note: str = "") -> Approval:
        ticket = self.get(ticket_id, user)
        self._require_decider(ticket, user)
        if len(note) < 3:
            raise DataValidationError("Say why the plan is rejected, so it can be reworked")
        return self._move(
            ticket, user, "rejected", "rejected", note,
            {"decided_by": user.username, "decided_at": now(), "decision_note": note},
        )

    def cancel(self, ticket_id: int, user: User, note: str = "") -> Approval:
        ticket = self.get(ticket_id, user)
        self._require_status(ticket, "pending_approval", "withdrawn")
        if not ticket.can_cancel:
            raise PermissionDeniedError(
                "Only the person who asked, or an administrator, can withdraw a request"
            )
        return self._move(
            ticket, user, "cancelled", "cancelled", note,
            {"decided_by": user.username, "decided_at": now(), "decision_note": note},
        )

    def complete(self, ticket_id: int, user: User, note: str = "") -> Approval:
        ticket = self.get(ticket_id, user)
        self._require_status(ticket, "approved", "marked carried out")
        if not ticket.can_complete:
            raise PermissionDeniedError("Marking a plan carried out needs the editor role")
        return self._move(
            ticket, user, "done", "completed", note,
            {"completed_by": user.username, "completed_at": now(), "completion_note": note},
        )

    # ----------------------------------------------------------- helpers

    @staticmethod
    def _require_status(ticket: Approval, expected: str, verb: str) -> None:
        if ticket.status != expected:
            raise ConflictError(
                f"Plan #{ticket.id} is {STATUS_WORDS[ticket.status]}, so it cannot be {verb}"
            )

    def _require_decider(self, ticket: Approval, user: User) -> None:
        self._require_status(ticket, "pending_approval", "decided")
        if not ticket.can_decide:
            raise PermissionDeniedError(ticket.decide_blocked_reason)

    def _move(
        self,
        ticket: Approval,
        user: User,
        to_status: str,
        event: str,
        note: str,
        fields: dict[str, str],
    ) -> Approval:
        # The ticket after the change, for working out who to tell.
        after = ticket.model_copy(update={"status": to_status, **fields})
        recipients = self.notifications.recipients(after, event, user.username)
        with self.database.connect() as connection:
            moved = self.approvals.move(
                connection, ticket.id, from_status=ticket.status, to_status=to_status, fields=fields
            )
            if not moved:
                current = self.approvals.get(ticket.id, connection)
                state = STATUS_WORDS[current.status] if current else "gone"
                raise ConflictError(
                    f"Plan #{ticket.id} was changed by someone else a moment ago and is now {state}"
                )
            self.approvals.add_event(connection, ticket.id, event, user.username, note)
            self.notifications.announce(connection, after, event, user.username, recipients, note)
        audit_event(
            f"approval_{event}",
            ticket_id=ticket.id,
            customer_id=ticket.customer_id,
            actor=user.username,
        )
        if event != "cancelled":
            # Kept with the customer so later analyses know what people decided.
            self.memory.record_approval(
                ticket.customer_id, ticket.id, event, user.username, note
            )
        return self.get(ticket.id, user)
