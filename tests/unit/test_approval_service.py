"""Approval rules, checked against a real SQLite file without the API in front."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.exceptions import (
    ConflictError,
    DataValidationError,
    PermissionDeniedError,
    RecordNotFoundError,
)
from app.models.crm import UserCreate
from app.models.domain import ActionItem, Recommendation
from app.repositories.approval_repository import ApprovalRepository
from app.repositories.customer_repository import CustomerRepository
from app.repositories.database import Database
from app.repositories.memory_repository import MemoryRepository
from app.repositories.user_repository import UserRepository
from app.services.approval_service import ApprovalService
from app.services.auth_service import AuthService
from app.services.memory_service import MemoryService
from app.services.notification_service import (
    NotificationService,
    webhook_payload,
    webhook_problem,
)

PASSWORD = "correct-horse-battery"
PLAN = Recommendation(
    executive_summary="Usage is falling before renewal.",
    actions=[
        ActionItem(
            priority=1,
            action="Offer an adoption workshop",
            owner="Customer success",
            rationale="Seats are idle",
            expected_impact="More active seats",
            approval_required=True,
        )
    ],
    do_not_do=[],
    evidence=[],
    confidence=0.8,
    generated_by="test",
)


class Desk:
    """A small office: two administrators, two editors and a viewer, and two customers."""

    def __init__(self, tmp_path: Path, *, approver_role: str = "admin", allow_self: bool = False):
        self.database = Database(tmp_path / "crm.db")
        self.database.initialize_operational_tables()
        with self.database.connect() as connection:
            connection.execute(
                "CREATE TABLE customer_current_features (customer_id TEXT PRIMARY KEY, customer_name TEXT)"
            )
            connection.executemany(
                "INSERT INTO customer_current_features VALUES (?, ?)",
                [("CUST-1", "Alder (sample)"), ("CUST-2", "Birch (sample)")],
            )
        self.users = UserRepository(self.database)
        auth = AuthService(self.users)
        for name, role in (
            ("ada", "admin"),
            ("amir", "admin"),
            ("eve", "editor"),
            ("eli", "editor"),
            ("vic", "viewer"),
        ):
            auth.create_user(
                UserCreate(username=name, display_name=name.title(), role=role, password=PASSWORD)
            )
        self.approvals = ApprovalRepository(self.database)
        self.memory = MemoryService(MemoryRepository(self.database))
        self.notifications = NotificationService(
            self.approvals, self.users, approver_role=approver_role
        )
        self.service = ApprovalService(
            self.database,
            self.approvals,
            CustomerRepository(self.database),
            self.notifications,
            self.memory,
            approver_role=approver_role,
            allow_self=allow_self,
        )

    def user(self, name: str):
        found = self.users.get(name)
        assert found is not None
        return found

    def ask(self, customer_id: str = "CUST-1", by: str = "eve") -> int:
        return self.service.request("analysis-1", customer_id, PLAN, by)

    def unread(self, name: str) -> list[str]:
        return [item.kind for item in self.notifications.inbox(name, unread_only=True)]


def test_a_request_waits_and_tells_every_approver_but_not_the_asker(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    ticket_id = desk.ask(by="eve")
    ticket = desk.service.get(ticket_id, desk.user("ada"))
    assert ticket.status == "pending_approval"
    assert ticket.requested_by == "eve"
    assert ticket.customer_name == "Alder (sample)"
    assert "Offer an adoption workshop" in ticket.body
    assert [event.event for event in ticket.events] == ["requested"]
    assert desk.unread("ada") == ["approval_requested"]
    assert desk.unread("amir") == ["approval_requested"]
    assert desk.unread("eve") == [] and desk.unread("eli") == [] and desk.unread("vic") == []


def test_approving_records_who_and_when_and_tells_the_asker(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    ticket_id = desk.ask(by="eve")
    approved = desk.service.approve(ticket_id, desk.user("ada"), "Go ahead this week")
    assert approved.status == "approved"
    assert approved.decided_by == "ada" and approved.decided_at
    assert approved.decision_note == "Go ahead this week"
    assert [(e.event, e.actor) for e in approved.events] == [("requested", "eve"), ("approved", "ada")]
    assert desk.unread("eve") == ["approval_approved"]
    assert "Go ahead this week" in desk.notifications.inbox("eve")[0].body
    memories = desk.memory.get_customer_memories("CUST-1")
    assert any(m.memory_type == "approval_approved" and "by ada" in m.content for m in memories)


def test_only_an_approver_who_did_not_ask_can_decide(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    by_editor = desk.ask("CUST-1", by="eve")
    by_admin = desk.ask("CUST-2", by="ada")
    with pytest.raises(PermissionDeniedError, match="admin role"):
        desk.service.approve(by_editor, desk.user("eli"))
    with pytest.raises(PermissionDeniedError, match="admin role"):
        desk.service.reject(by_editor, desk.user("vic"), "no")
    with pytest.raises(PermissionDeniedError, match="someone else"):
        desk.service.approve(by_admin, desk.user("ada"))
    assert desk.service.get(by_admin, desk.user("ada")).can_decide is False
    assert desk.service.get(by_admin, desk.user("amir")).can_decide is True
    assert desk.service.approve(by_admin, desk.user("amir")).status == "approved"
    assert desk.service.get(by_editor, desk.user("ada")).status == "pending_approval"


def test_policy_can_let_editors_approve_and_allow_own_requests(tmp_path: Path) -> None:
    peers = Desk(tmp_path / "peers", approver_role="editor")
    ticket_id = peers.ask(by="eve")
    assert peers.unread("eli") == ["approval_requested"]
    with pytest.raises(PermissionDeniedError, match="someone else"):
        peers.service.approve(ticket_id, peers.user("eve"))
    assert peers.service.approve(ticket_id, peers.user("eli")).decided_by == "eli"

    solo = Desk(tmp_path / "solo", allow_self=True)
    own = solo.ask(by="ada")
    assert solo.service.approve(own, solo.user("ada")).status == "approved"


def test_rejecting_needs_a_reason_and_ends_the_request(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    ticket_id = desk.ask(by="eve")
    with pytest.raises(DataValidationError, match="why"):
        desk.service.reject(ticket_id, desk.user("ada"), "")
    rejected = desk.service.reject(ticket_id, desk.user("ada"), "Discount is too deep")
    assert rejected.status == "rejected" and rejected.decision_note == "Discount is too deep"
    assert desk.unread("eve") == ["approval_rejected"]
    for action in (desk.service.approve, desk.service.complete, desk.service.cancel):
        with pytest.raises(ConflictError, match="rejected"):
            action(ticket_id, desk.user("ada"), "again")
    # A rejected plan no longer blocks a reworked one.
    assert desk.ask(by="eve") != ticket_id


def test_a_status_never_moves_twice(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    ticket_id = desk.ask(by="eve")
    desk.service.approve(ticket_id, desk.user("ada"))
    with pytest.raises(ConflictError, match="approved"):
        desk.service.approve(ticket_id, desk.user("amir"))
    with pytest.raises(ConflictError, match="approved"):
        desk.service.reject(ticket_id, desk.user("amir"), "too late")
    # The same guard at the database: a stale writer changes nothing.
    with desk.database.connect() as connection:
        assert not desk.approvals.move(
            connection,
            ticket_id,
            from_status="pending_approval",
            to_status="rejected",
            fields={"decided_by": "amir"},
        )
    assert desk.service.get(ticket_id, desk.user("ada")).decided_by == "ada"


def test_one_request_per_customer_waits_at_a_time(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    first = desk.ask("CUST-1", by="eve")
    with pytest.raises(ConflictError, match=f"#{first}"):
        desk.service.ensure_can_request("CUST-1")
    with pytest.raises(ConflictError):
        desk.ask("CUST-1", by="eli")
    desk.ask("CUST-2", by="eli")  # another customer is not affected
    desk.service.approve(first, desk.user("ada"))
    desk.service.ensure_can_request("CUST-1")


def test_withdrawing_is_for_the_asker_or_an_administrator(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    ticket_id = desk.ask(by="eve")
    with pytest.raises(PermissionDeniedError):
        desk.service.cancel(ticket_id, desk.user("eli"))
    withdrawn = desk.service.cancel(ticket_id, desk.user("eve"), "Customer renewed")
    assert withdrawn.status == "cancelled"
    assert [e.event for e in withdrawn.events] == ["requested", "cancelled"]
    second = desk.ask(by="eve")
    assert desk.service.cancel(second, desk.user("ada")).status == "cancelled"


def test_carrying_out_an_approved_plan_closes_it_and_tells_the_others(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    ticket_id = desk.ask(by="eve")
    with pytest.raises(ConflictError, match="waiting"):
        desk.service.complete(ticket_id, desk.user("eve"))
    desk.service.approve(ticket_id, desk.user("ada"))
    desk.notifications.mark_read("eve")
    with pytest.raises(PermissionDeniedError):
        desk.service.complete(ticket_id, desk.user("vic"))
    done = desk.service.complete(ticket_id, desk.user("eli"), "Workshop held")
    assert done.status == "done" and done.completed_by == "eli"
    assert done.completion_note == "Workshop held"
    assert "approval_completed" in desk.unread("ada")
    assert desk.unread("eve") == ["approval_completed"]
    assert desk.unread("eli") == []
    assert desk.service.counts() == {"waiting": 0, "approved": 0}


def test_views_and_missing_requests(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    waiting = desk.ask("CUST-1", by="eve")
    approved = desk.ask("CUST-2", by="eve")
    desk.service.approve(approved, desk.user("ada"))
    ada = desk.user("ada")
    assert [t.id for t in desk.service.list(ada, view="waiting")] == [waiting]
    assert [t.id for t in desk.service.list(ada, view="approved")] == [approved]
    assert {t.id for t in desk.service.list(ada, view="open")} == {waiting, approved}
    assert desk.service.list(ada, view="closed") == []
    assert [t.id for t in desk.service.list(ada, view="all", customer_id="CUST-2")] == [approved]
    with pytest.raises(DataValidationError):
        desk.service.list(ada, view="nonsense")
    with pytest.raises(RecordNotFoundError):
        desk.service.get(999, ada)


def test_notifications_belong_to_their_recipient(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    desk.ask(by="eve")
    note = desk.notifications.inbox("ada")[0]
    assert note.ticket_status == "pending_approval"
    assert desk.notifications.mark_read("amir", note.id) == 0  # not amir's to mark
    assert desk.notifications.unread_count("ada") == 1
    assert desk.notifications.mark_read("ada", note.id) == 1
    assert desk.notifications.unread_count("ada") == 0
    assert desk.notifications.unread_count("amir") == 1
    assert desk.notifications.mark_read("amir") == 1


def test_people_who_left_are_not_notified(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    desk.users.update("amir", active=0)
    desk.ask(by="eve")
    assert desk.unread("amir") == []
    assert desk.unread("ada") == ["approval_requested"]


def test_old_tickets_get_the_new_columns_and_can_be_decided(tmp_path: Path) -> None:
    database = Database(tmp_path / "old.db")
    with database.connect() as connection:
        connection.executescript(
            """
            CREATE TABLE retention_tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT, analysis_id TEXT NOT NULL,
                customer_id TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending_approval',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO retention_tickets(analysis_id, customer_id, title, body)
            VALUES ('a', 'CUST-1', 'Old', 'one'), ('b', 'CUST-1', 'Old', 'two');
            """
        )
    database.initialize_operational_tables()  # two waiting for one customer must not stop start-up
    database.initialize_operational_tables()
    repository = ApprovalRepository(database)
    old = repository.list(statuses=("pending_approval",))
    assert [ticket.requested_by for ticket in old] == ["", ""]
    assert old[0].customer_name == ""  # no customer table yet


def test_webhook_address_and_message_shapes() -> None:
    assert webhook_problem("", "text") == ""
    assert webhook_problem("https://hooks.example.com/x", "text") == ""
    assert webhook_problem("http://127.0.0.1:9/x", "wecom") == ""
    assert "https" in webhook_problem("http://hooks.example.com/x", "text")
    assert "one of" in webhook_problem("https://hooks.example.com/x", "pigeon")
    assert "not a URL" in webhook_problem("hooks", "text")
    assert webhook_payload("hi", "text") == {"text": "hi"}
    assert webhook_payload("hi", "feishu") == {"msg_type": "text", "content": {"text": "hi"}}
    assert webhook_payload("hi", "wecom") == {"msgtype": "text", "text": {"content": "hi"}}
