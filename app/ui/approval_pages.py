"""Console pages for approvals and the inbox that tells people about them."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from app.ui.crm_pages import Api, Session, customer_label, error_text

VIEW_LABELS = {
    "waiting": "Waiting for a decision",
    "approved": "Approved, to carry out",
    "closed": "Closed",
}
STATUS_LABELS = {
    "pending_approval": "🟡 Waiting for a decision",
    "approved": "🟢 Approved, not carried out yet",
    "rejected": "🔴 Rejected",
    "cancelled": "⚪ Withdrawn",
    "done": "✅ Carried out",
}


def _when(timestamp: str | None) -> str:
    """`2026-12-27T04:20:10+00:00` -> `2026-12-27 04:20 UTC`."""
    if not timestamp:
        return ""
    return timestamp.replace("T", " ")[:16] + " UTC"


def _flash(message: str) -> None:
    st.session_state["approval_flash"] = message


def _show_flash() -> None:
    message = st.session_state.pop("approval_flash", None)
    if message:
        st.success(message)


def badge_counts(api: Api) -> dict[str, int]:
    """Numbers for the sidebar. A failure here must never stop the console from drawing."""
    try:
        waiting = int(api.get("/v1/approvals/counts").get("waiting", 0))
        unread = int(api.get("/v1/notifications/unread-count").get("unread", 0))
    except Exception:  # noqa: BLE001
        return {"Approvals": 0, "Inbox": 0}
    return {"Approvals": waiting, "Inbox": unread}


# ---------------------------------------------------------------- approvals


def _act(api: Api, ticket_id: int, action: str, note: str, done_message: str) -> None:
    try:
        api.send("POST", f"/v1/approvals/{ticket_id}/{action}", {"note": note})
    except Exception as exc:  # noqa: BLE001
        st.error(error_text(exc))
    else:
        _flash(done_message)
        st.rerun()


def _trail(ticket: dict) -> list[str]:
    lines = [f"Asked by **{ticket['requested_by'] or 'unknown'}** · {_when(ticket['created_at'])}"]
    if ticket["decided_by"]:
        word = {"approved": "Approved", "done": "Approved", "rejected": "Rejected"}.get(
            ticket["status"], "Withdrawn"
        )
        line = f"{word} by **{ticket['decided_by']}** · {_when(ticket['decided_at'])}"
        if ticket["decision_note"]:
            line += f" — {ticket['decision_note']}"
        lines.append(line)
    if ticket["completed_by"]:
        line = f"Carried out by **{ticket['completed_by']}** · {_when(ticket['completed_at'])}"
        if ticket["completion_note"]:
            line += f" — {ticket['completion_note']}"
        lines.append(line)
    return lines


def _ticket_card(api: Api, ticket: dict) -> None:
    ticket_id = ticket["id"]
    with st.container(border=True):
        st.markdown(f"**Plan #{ticket_id} · {customer_label(ticket)}**")
        st.caption(STATUS_LABELS.get(ticket["status"], ticket["status"]))
        for line in _trail(ticket):
            st.markdown(line)
        with st.expander("The plan"):
            st.text(ticket["body"])

        if ticket["can_decide"]:
            note = st.text_input(
                "Note for the person who asked (needed to reject)",
                key=f"approval_note_{ticket_id}",
                max_chars=2000,
            )
            approve, reject, _ = st.columns([1, 1, 3])
            if approve.button("Approve", key=f"approve_{ticket_id}", type="primary"):
                _act(api, ticket_id, "approve", note, f"Plan #{ticket_id} approved.")
            if reject.button("Reject", key=f"reject_{ticket_id}"):
                _act(api, ticket_id, "reject", note, f"Plan #{ticket_id} rejected.")
        elif ticket["decide_blocked_reason"]:
            st.caption(ticket["decide_blocked_reason"])

        if ticket["can_cancel"] and st.button("Withdraw the request", key=f"cancel_{ticket_id}"):
            _act(api, ticket_id, "cancel", "", f"Plan #{ticket_id} withdrawn.")

        if ticket["can_complete"]:
            note = st.text_input(
                "What was done (optional)", key=f"complete_note_{ticket_id}", max_chars=2000
            )
            if st.button("Mark carried out", key=f"complete_{ticket_id}", type="primary"):
                _act(api, ticket_id, "complete", note, f"Plan #{ticket_id} marked carried out.")


def approvals_page(api: Api, session: Session, demo_account: bool) -> None:
    st.title("Approvals")
    policy = api.get("/v1/approvals/policy")
    own = (
        "people may decide their own requests"
        if policy["allow_self"]
        else "nobody decides a request they made themselves"
    )
    st.caption(
        f"Plans sent for approval. Deciding needs the {policy['approver_role']} role, and {own}."
    )
    if demo_account:
        st.info(
            "The demo has two people, Demo user and Demo team lead. To decide a request you made, "
            "sign out and enter as the other one.",
            icon="ℹ️",
        )
    _show_flash()

    counts = api.get("/v1/approvals/counts")
    m1, m2 = st.columns(2)
    m1.metric("Waiting for a decision", counts["waiting"])
    m2.metric("Approved, to carry out", counts["approved"])

    view = st.segmented_control(
        "Show",
        list(VIEW_LABELS),
        format_func=lambda value: VIEW_LABELS[value],
        default="waiting",
        key="approval_view",
        label_visibility="collapsed",
    ) or "waiting"
    tickets = api.get("/v1/approvals", {"view": view})
    if not tickets:
        empty = {
            "waiting": "Nothing is waiting. To ask for an approval, run an analysis on the "
            "Customer Analysis page with “Send the plan for approval” ticked.",
            "approved": "No approved plan is waiting to be carried out.",
            "closed": "No request has been closed yet.",
        }
        st.info(empty[view])
        return
    for ticket in tickets:
        _ticket_card(api, ticket)


# -------------------------------------------------------------------- inbox


def inbox_page(api: Api, session: Session) -> None:
    st.title("Inbox")
    st.caption("What happened to approval requests that involve you. Unread first.")
    _show_flash()
    notifications = api.get("/v1/notifications")
    unread = [item for item in notifications if not item["read_at"]]
    left, right = st.columns([4, 1])
    left.metric("Unread", len(unread))
    if unread and right.button("Mark all read", use_container_width=True):
        try:
            api.send("POST", "/v1/notifications/read-all")
        except Exception as exc:  # noqa: BLE001
            st.error(error_text(exc))
        else:
            st.rerun()

    if not notifications:
        st.info(
            "Nothing yet. You are told here when a plan needs your decision, and when a plan "
            "you sent is approved, rejected or carried out."
        )
    for item in notifications:
        with st.container(border=True):
            body, action = st.columns([5, 1])
            marker = "" if item["read_at"] else "🔵 "
            body.markdown(f"{marker}**{item['title']}**  \n{item['body']}")
            now = STATUS_LABELS.get(item["ticket_status"] or "", "")
            body.caption(_when(item["created_at"]) + (f" · now: {now}" if now else ""))
            if not item["read_at"] and action.button("Mark read", key=f"read_{item['id']}"):
                try:
                    api.send("POST", f"/v1/notifications/{item['id']}/read")
                except Exception as exc:  # noqa: BLE001
                    st.error(error_text(exc))
                else:
                    st.rerun()

    if session.is_admin:
        with st.expander("Chat webhook (administrators)"):
            status = api.get("/v1/notifications/webhook")
            if status["problem"]:
                st.error(f"The webhook is off: {status['problem']}.")
            elif not status["enabled"]:
                st.write(
                    "Off. Set `NOTIFY_WEBHOOK_URL` to post a one-line message to a chat group "
                    "for each approval event. The message has the plan number and customer ID, "
                    "never the plan text or notes."
                )
            else:
                st.write(f"On, sending in the `{status['format']}` format.")
            if status["deliveries"]:
                st.dataframe(
                    pd.DataFrame(status["deliveries"])[
                        ["created_at", "event", "message", "status", "error"]
                    ],
                    use_container_width=True,
                    hide_index=True,
                )
