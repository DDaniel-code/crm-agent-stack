"""Tell people about approval events: an in-app inbox, and optionally a chat webhook.

The inbox always works. The webhook is off unless NOTIFY_WEBHOOK_URL is set; its messages
are one line with the request number and customer ID, never the plan text.
"""

from __future__ import annotations

import ipaddress
import sqlite3
from urllib.parse import urlsplit

import httpx

from app.core.logging import audit_event
from app.models.approvals import Approval, Delivery, Notification
from app.models.crm import ROLE_RANK
from app.repositories.approval_repository import ApprovalRepository
from app.repositories.user_repository import UserRepository

WEBHOOK_FORMATS = ("text", "feishu", "wecom")
WEBHOOK_TIMEOUT_SECONDS = 5.0


def webhook_payload(message: str, webhook_format: str) -> dict:
    """The JSON body each chat tool expects for a plain text message."""
    if webhook_format == "feishu":
        return {"msg_type": "text", "content": {"text": message}}
    if webhook_format == "wecom":  # WeCom and DingTalk robots take the same shape
        return {"msgtype": "text", "text": {"content": message}}
    return {"text": message}  # Slack and tools compatible with it


def webhook_problem(url: str, webhook_format: str) -> str:
    """Why this webhook cannot be used, or an empty string when it can."""
    if not url:
        return ""
    if webhook_format not in WEBHOOK_FORMATS:
        return f"NOTIFY_WEBHOOK_FORMAT must be one of {', '.join(WEBHOOK_FORMATS)}"
    parts = urlsplit(url)
    host = parts.hostname or ""
    if not host:
        return "NOTIFY_WEBHOOK_URL is not a URL"
    if parts.scheme == "https":
        return ""
    local = host == "localhost"
    try:
        local = local or ipaddress.ip_address(host).is_loopback
    except ValueError:
        pass
    if parts.scheme == "http" and local:
        return ""
    return "NOTIFY_WEBHOOK_URL must use https (http is accepted only for this machine)"


class NotificationService:
    def __init__(
        self,
        approvals: ApprovalRepository,
        users: UserRepository,
        *,
        approver_role: str = "admin",
        webhook_url: str = "",
        webhook_format: str = "text",
    ):
        self.approvals = approvals
        self.users = users
        self.approver_role = approver_role
        self.webhook_format = webhook_format
        self.webhook_problem = webhook_problem(webhook_url, webhook_format)
        self.webhook_url = "" if self.webhook_problem else webhook_url
        if self.webhook_problem:
            audit_event("notification_webhook_disabled", reason=self.webhook_problem)

    @property
    def webhook_enabled(self) -> bool:
        return bool(self.webhook_url)

    # ------------------------------------------------------------ recipients

    def approvers(self) -> list[str]:
        minimum = ROLE_RANK[self.approver_role]
        return [
            user.username
            for user in self.users.list()
            if user.active and ROLE_RANK[user.role] >= minimum
        ]

    def _is_active_user(self, username: str | None) -> bool:
        user = self.users.get(username) if username else None
        return bool(user and user.active)

    def recipients(self, ticket: Approval, event: str, actor: str) -> list[str]:
        """Who should hear about this event. The person who caused it is never told."""
        if event == "requested":
            names = self.approvers()
        elif event in {"approved", "rejected"}:
            names = [ticket.requested_by]
        elif event == "completed":
            names = [ticket.decided_by or "", ticket.requested_by]
        else:  # cancelled: the request simply leaves the waiting list
            names = []
        unique = dict.fromkeys(name for name in names if name and name != actor)
        return [name for name in unique if self._is_active_user(name)]

    # --------------------------------------------------------------- writing

    def announce(
        self,
        connection: sqlite3.Connection,
        ticket: Approval,
        event: str,
        actor: str,
        recipients: list[str],
        note: str = "",
    ) -> None:
        """Write the inbox rows and queue the webhook message, inside the caller's transaction."""
        subject = f"#{ticket.id} for {ticket.customer_id}"
        titles = {
            "requested": f"Approval needed: plan {subject}",
            "approved": f"Approved: plan {subject}",
            "rejected": f"Rejected: plan {subject}",
            "completed": f"Carried out: plan {subject}",
            "cancelled": f"Withdrawn: plan {subject}",
        }
        verbs = {
            "requested": "asked for approval",
            "approved": "approved it",
            "rejected": "rejected it",
            "completed": "marked it carried out",
            "cancelled": "withdrew it",
        }
        body = f"{actor} {verbs[event]}." + (f" Note: {note}" if note else "")
        for recipient in recipients:
            self.approvals.add_notification(
                connection,
                recipient=recipient,
                kind=f"approval_{event}",
                title=titles[event],
                body=body,
                ticket_id=ticket.id,
                customer_id=ticket.customer_id,
            )
        if self.webhook_enabled:
            # No note and no plan text: this line leaves the system.
            self.approvals.queue_delivery(
                connection,
                ticket_id=ticket.id,
                event=event,
                message=f"[CRM] {titles[event]} ({actor} {verbs[event]})",
            )

    # ----------------------------------------------------------------- inbox

    def inbox(self, username: str, *, unread_only: bool = False) -> list[Notification]:
        return self.approvals.list_notifications(username, unread_only=unread_only)

    def unread_count(self, username: str) -> int:
        return self.approvals.unread_count(username)

    def mark_read(self, username: str, notification_id: int | None = None) -> int:
        return self.approvals.mark_read(username, notification_id)

    # --------------------------------------------------------------- webhook

    def deliver_queued(self) -> list[Delivery]:
        """Send what is queued. A failure is recorded and never raised: it must not undo a decision."""
        if not self.webhook_enabled:
            return []
        finished = []
        for delivery in self.approvals.claim_queued_deliveries():
            error = ""
            try:
                response = httpx.post(
                    self.webhook_url,
                    json=webhook_payload(delivery.message, self.webhook_format),
                    timeout=WEBHOOK_TIMEOUT_SECONDS,
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                error = f"HTTP {exc.response.status_code}"
            except httpx.HTTPError as exc:
                error = type(exc).__name__
            self.approvals.finish_delivery(delivery.id, sent=not error, error=error)
            audit_event(
                "notification_webhook_" + ("sent" if not error else "failed"),
                delivery_id=delivery.id,
                ticket_id=delivery.ticket_id,
                approval_event=delivery.event,
                error=error,
            )
            finished.append(delivery)
        return finished

    def deliveries(self, limit: int = 50) -> list[Delivery]:
        return self.approvals.list_deliveries(limit)
