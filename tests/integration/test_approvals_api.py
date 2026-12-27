"""The approval flow through the API: ask, get told, decide, carry out."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tests.conftest import sign_in


def as_user(client, name: str) -> dict[str, str]:
    return sign_in(client, name)


def ask(client, headers: dict[str, str], customer_id: str = "CUST-0001") -> int:
    response = client.post(
        "/v1/analysis", json={"customer_id": customer_id, "create_ticket": True}, headers=headers
    )
    assert response.status_code == 200, response.text
    ticket_id = response.json()["data"]["ticket_id"]
    assert ticket_id is not None
    return ticket_id


def test_the_whole_flow_from_request_to_done(api) -> None:
    client = api()
    eve, ada, vic = as_user(client, "eve"), as_user(client, "ada"), as_user(client, "vic")

    ticket_id = ask(client, eve)
    assert client.get("/v1/operations/dashboard", headers=eve).json()["summary"]["pending_approvals"] == 1
    assert client.get("/v1/approvals/counts", headers=vic).json() == {"waiting": 1, "approved": 0}

    # The approver is told; the asker is not.
    assert client.get("/v1/notifications/unread-count", headers=ada).json() == {"unread": 1}
    assert client.get("/v1/notifications/unread-count", headers=eve).json() == {"unread": 0}
    notice = client.get("/v1/notifications", headers=ada).json()[0]
    assert notice["kind"] == "approval_requested" and notice["ticket_id"] == ticket_id
    assert notice["ticket_status"] == "pending_approval"

    # What each person may do is spelled out for the console.
    seen_by_eve = client.get(f"/v1/approvals/{ticket_id}", headers=eve).json()
    assert (seen_by_eve["can_decide"], seen_by_eve["can_cancel"]) == (False, True)
    assert "admin role" in seen_by_eve["decide_blocked_reason"]
    seen_by_ada = client.get(f"/v1/approvals/{ticket_id}", headers=ada).json()
    assert (seen_by_ada["can_decide"], seen_by_ada["can_complete"]) == (True, False)
    assert seen_by_ada["customer_name"].endswith("(sample)")

    assert client.post(f"/v1/approvals/{ticket_id}/approve", headers=eve).status_code == 403
    assert client.post(f"/v1/approvals/{ticket_id}/approve", headers=vic).status_code == 403

    approved = client.post(
        f"/v1/approvals/{ticket_id}/approve", json={"note": "  Go ahead  "}, headers=ada
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert approved.json()["decided_by"] == "ada"
    assert approved.json()["decision_note"] == "Go ahead"
    assert client.post(f"/v1/approvals/{ticket_id}/reject", json={"note": "late"}, headers=ada).status_code == 409

    told = client.get("/v1/notifications", params={"unread_only": True}, headers=eve).json()
    assert [item["kind"] for item in told] == ["approval_approved"]
    assert client.post(f"/v1/notifications/{told[0]['id']}/read", headers=ada).status_code == 404
    assert client.post(f"/v1/notifications/{told[0]['id']}/read", headers=eve).status_code == 200
    assert client.get("/v1/notifications/unread-count", headers=eve).json() == {"unread": 0}

    assert client.post(f"/v1/approvals/{ticket_id}/complete", headers=vic).status_code == 403
    done = client.post(
        f"/v1/approvals/{ticket_id}/complete", json={"note": "Workshop held"}, headers=eve
    ).json()
    assert done["status"] == "done" and done["completed_by"] == "eve"
    assert [(e["event"], e["actor"]) for e in done["events"]] == [
        ("requested", "eve"),
        ("approved", "ada"),
        ("completed", "eve"),
    ]
    assert client.get("/v1/approvals", params={"view": "open"}, headers=eve).json() == []
    closed = client.get("/v1/approvals", params={"view": "closed"}, headers=eve).json()
    assert [item["id"] for item in closed] == [ticket_id]
    assert client.post("/v1/notifications/read-all", headers=ada).json() == {"marked": 2}

    # The decision is kept with the customer for later analyses.
    memories = client.container.memory_service.get_customer_memories("CUST-0001")
    assert {"approval_approved", "approval_completed"} <= {m.memory_type for m in memories}

    # The trace page shows who decided.
    traced = client.get("/v1/operations/traces", headers=eve).json()["tickets"][0]
    assert traced["decided_by"] == "ada" and traced["status"] == "done"


def test_a_second_request_for_the_same_customer_is_refused_before_the_analysis_runs(api) -> None:
    client = api()
    first = ask(client, as_user(client, "eve"))
    again = client.post("/v1/analysis", json={"customer_id": "CUST-0001", "create_ticket": True})
    assert again.status_code == 409
    assert f"#{first}" in again.json()["detail"]
    # Analysing without asking still works, and so does another customer.
    assert client.post("/v1/analysis", json={"customer_id": "CUST-0001"}).status_code == 200
    ask(client, as_user(client, "eve"), "CUST-0002")


def test_rejecting_needs_a_reason_and_withdrawing_is_limited(api) -> None:
    client = api()
    eve, ada = as_user(client, "eve"), as_user(client, "ada")
    ticket_id = ask(client, eve)
    assert client.post(f"/v1/approvals/{ticket_id}/reject", headers=ada).status_code == 422
    rejected = client.post(
        f"/v1/approvals/{ticket_id}/reject", json={"note": "Discount too deep"}, headers=ada
    )
    assert rejected.json()["status"] == "rejected"
    second = ask(client, eve)
    assert client.post(f"/v1/approvals/{second}/cancel", headers=as_user(client, "vic")).status_code == 403
    assert client.post(f"/v1/approvals/{second}/cancel", headers=eve).json()["status"] == "cancelled"
    assert client.get("/v1/approvals/999", headers=eve).status_code == 404
    assert client.get("/v1/approvals", params={"view": "nonsense"}, headers=eve).status_code == 422


def test_viewers_cannot_ask_and_nothing_works_signed_out(api) -> None:
    client = api(role=None)
    for path in ("/v1/approvals", "/v1/approvals/policy", "/v1/notifications", "/v1/notifications/unread-count"):
        assert client.get(path).status_code == 401, path
    assert client.post("/v1/approvals/1/approve").status_code == 401
    vic = as_user(client, "vic")
    refused = client.post(
        "/v1/analysis", json={"customer_id": "CUST-0001", "create_ticket": True}, headers=vic
    )
    assert refused.status_code == 403
    assert client.get("/v1/notifications/webhook", headers=vic).status_code == 403
    assert client.get("/v1/approvals/policy", headers=vic).json() == {
        "approver_role": "admin",
        "allow_self": False,
    }


def test_the_two_demo_people_can_show_the_flow_to_each_other(api) -> None:
    client = api(role=None, auth_demo_account=True, approval_approver_role="editor")
    member = client.post("/v1/auth/demo").json()
    lead = client.post("/v1/auth/demo", params={"persona": "lead"}).json()
    assert (member["user"]["username"], lead["user"]["username"]) == ("demo", "demo-lead")
    assert lead["user"]["role"] == "editor"
    assert client.post("/v1/auth/demo", params={"persona": "boss"}).status_code == 401
    member_h = {"Authorization": f"Bearer {member['token']}"}
    lead_h = {"Authorization": f"Bearer {lead['token']}"}

    ticket_id = ask(client, member_h)
    own = client.post(f"/v1/approvals/{ticket_id}/approve", headers=member_h)
    assert own.status_code == 403 and "someone else" in own.json()["detail"]
    assert client.get("/v1/notifications/unread-count", headers=lead_h).json() == {"unread": 1}
    assert client.post(f"/v1/approvals/{ticket_id}/approve", headers=lead_h).json()["status"] == "approved"
    assert client.get("/v1/notifications/unread-count", headers=member_h).json() == {"unread": 1}


def test_demo_people_are_shut_out_when_the_demo_is_off(api) -> None:
    on = api(role=None, auth_demo_account=True)
    lead = on.post("/v1/auth/demo", params={"persona": "lead"}).json()
    lead_h = {"Authorization": f"Bearer {lead['token']}"}
    assert on.get("/v1/auth/me", headers=lead_h).status_code == 200
    off = api(role=None, keep_database=True, auth_demo_account=False)  # restarted with the demo off
    assert off.get("/v1/auth/me", headers=lead_h).status_code == 401
    assert off.post("/v1/auth/demo", params={"persona": "lead"}).status_code == 401


class _ChatTool(BaseHTTPRequestHandler):
    """A stand-in for a chat tool's incoming webhook. It keeps what it is sent."""

    received: list[dict] = []
    answer = 200

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        type(self).received.append(json.loads(self.rfile.read(length)))
        self.send_response(type(self).answer)
        self.end_headers()

    def log_message(self, *args) -> None:
        pass


@pytest.fixture
def chat_tool():
    _ChatTool.received, _ChatTool.answer = [], 200
    server = HTTPServer(("127.0.0.1", 0), _ChatTool)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/hook"
    server.shutdown()
    server.server_close()


def test_the_webhook_gets_one_line_per_event_without_the_plan_or_the_note(api, chat_tool) -> None:
    client = api(notify_webhook_url=chat_tool, notify_webhook_format="wecom")
    eve, ada = as_user(client, "eve"), as_user(client, "ada")
    ticket_id = ask(client, eve)
    client.post(
        f"/v1/approvals/{ticket_id}/approve", json={"note": "private remark"}, headers=ada
    )
    messages = [item["text"]["content"] for item in _ChatTool.received]
    assert len(messages) == 2
    assert f"#{ticket_id} for CUST-0001" in messages[0] and "eve asked for approval" in messages[0]
    assert "ada approved it" in messages[1]
    assert all("private remark" not in text and "executive" not in text.lower() for text in messages)
    status = client.get("/v1/notifications/webhook", headers=ada).json()
    assert status["enabled"] is True and status["problem"] == ""
    assert [item["status"] for item in status["deliveries"]] == ["sent", "sent"]


def test_a_failing_webhook_is_recorded_and_never_undoes_the_decision(api, chat_tool) -> None:
    client = api(notify_webhook_url=chat_tool)
    eve, ada = as_user(client, "eve"), as_user(client, "ada")
    ticket_id = ask(client, eve)
    _ChatTool.answer = 500
    approved = client.post(f"/v1/approvals/{ticket_id}/approve", headers=ada)
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    deliveries = client.get("/v1/notifications/webhook", headers=ada).json()["deliveries"]
    assert [(item["event"], item["status"], item["error"]) for item in deliveries] == [
        ("approved", "failed", "HTTP 500"),
        ("requested", "sent", ""),
    ]
    # In-app notifications do not depend on the webhook.
    assert client.get("/v1/notifications/unread-count", headers=eve).json() == {"unread": 1}


def test_an_unreachable_or_unsafe_webhook_sends_nothing(api) -> None:
    dead = api(notify_webhook_url="http://127.0.0.1:9/hook")
    eve, ada = as_user(dead, "eve"), as_user(dead, "ada")
    ask(dead, eve)
    delivery = dead.get("/v1/notifications/webhook", headers=ada).json()["deliveries"][0]
    assert delivery["status"] == "failed" and delivery["error"]

    unsafe = api(keep_database=True, notify_webhook_url="http://hooks.example.com/x")
    ask(unsafe, as_user(unsafe, "eve"), "CUST-0003")
    status = unsafe.get("/v1/notifications/webhook", headers=as_user(unsafe, "ada")).json()
    assert status["enabled"] is False and "https" in status["problem"]
    assert [item["status"] for item in status["deliveries"]] == ["failed"]  # only the earlier one
