"""Console pages for the records people enter: sign-in, customers, follow-ups and users.

Each page takes the console's API client, so this module has no settings of its own.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

import httpx
import pandas as pd
import streamlit as st

VIEWS = ["Directory", "Customer record", "New customer", "Import"]
FOLLOW_UP_KINDS = {"call": "Call", "email": "Email", "meeting": "Meeting", "note": "Note"}
ENTERED_FIELDS = [
    "customer_name",
    "segment",
    "region",
    "customer_notes",
    "licensed_seats",
    "active_seat_ratio_30d",
    "champion_count",
    "tenure_months",
    "monthly_revenue",
    "logins_30d",
    "usage_change_pct",
    "support_tickets_90d",
    "nps",
    "days_to_renewal",
    "payment_failures_90d",
    "onboarding_complete",
]
FIELD_LABELS = {
    "customer_name": "Name",
    "segment": "Segment",
    "region": "Region",
    "customer_notes": "Notes",
    "licensed_seats": "Licensed seats",
    "active_seat_ratio_30d": "Active seat ratio (30 days)",
    "champion_count": "Champions",
    "tenure_months": "Tenure (months)",
    "monthly_revenue": "Monthly revenue",
    "logins_30d": "Logins (30 days)",
    "usage_change_pct": "Usage change %",
    "support_tickets_90d": "Support tickets (90 days)",
    "nps": "NPS",
    "days_to_renewal": "Days to renewal",
    "payment_failures_90d": "Payment failures (90 days)",
    "onboarding_complete": "Onboarding complete",
}


class Api(Protocol):
    def get(self, path: str, params: dict[str, Any] | None = None) -> Any: ...

    def send(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any: ...

    def text(self, path: str) -> str: ...


@dataclass
class Session:
    username: str
    display_name: str
    role: str

    @property
    def can_edit(self) -> bool:
        return self.role in {"editor", "admin"}

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def error_text(exc: Exception) -> str:
    """The API's own explanation when there is one."""
    if isinstance(exc, httpx.HTTPStatusError):
        try:
            detail = exc.response.json().get("detail")
        except (ValueError, AttributeError):
            detail = exc.response.text.strip()
        if isinstance(detail, list):
            parts = []
            for item in detail:
                location = ".".join(str(part) for part in item.get("loc", []) if part != "body")
                parts.append(f"{location}: {item.get('msg', '')}" if location else item.get("msg", ""))
            detail = "; ".join(parts)
        elif isinstance(detail, dict):
            detail = json.dumps(detail, ensure_ascii=False)
        return str(detail) if detail else f"The API returned HTTP {exc.response.status_code}."
    if isinstance(exc, httpx.HTTPError):
        return "The API could not be reached. Try again in a moment."
    return str(exc)


def customer_label(customer: dict) -> str:
    name = customer.get("customer_name") or ""
    return f"{customer['customer_id']} · {name}" if name else customer["customer_id"]


def _flash(message: str) -> None:
    st.session_state["crm_flash"] = message


def _show_flash() -> None:
    message = st.session_state.pop("crm_flash", None)
    if message:
        st.success(message)


def demo_notice(demo_account: bool) -> None:
    if demo_account:
        st.warning(
            "Demo mode: anyone can enter without a password. Do not type real personal data here. "
            "Set AUTH_DEMO_ACCOUNT=false before using real records.",
            icon="⚠️",
        )


# ------------------------------------------------------------------ sign-in


def sign_in_page(api: Api, demo_account: bool) -> dict | None:
    """Render the sign-in form. Returns the new session when someone has just signed in."""
    st.title("Sign in")
    st.caption("Customer records, follow-ups and analysis are available after sign-in.")
    left, right = st.columns([1, 1])
    session: dict | None = None
    with left:
        with st.form("sign_in"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign in", type="primary", use_container_width=True)
        if submitted:
            if not username or not password:
                st.error("Enter a username and a password.")
            else:
                try:
                    session = api.send(
                        "POST", "/v1/auth/login", {"username": username, "password": password}
                    )
                except Exception as exc:  # noqa: BLE001
                    st.error(error_text(exc))
    with right:
        if demo_account:
            st.markdown("#### Just looking?")
            st.write("The demo account opens the console with sample data. No password needed.")
            if st.button("Enter the demo", use_container_width=True):
                try:
                    session = api.send("POST", "/v1/auth/demo")
                except Exception as exc:  # noqa: BLE001
                    st.error(error_text(exc))
            st.caption(
                "A second demo person lets you see approvals from both sides: send a plan for "
                "approval as the demo user, then decide it as the team lead."
            )
            if st.button("Enter as the team lead", use_container_width=True):
                try:
                    session = api.send("POST", "/v1/auth/demo?persona=lead")
                except Exception as exc:  # noqa: BLE001
                    st.error(error_text(exc))
        else:
            st.markdown("#### Need an account?")
            st.write(
                "An administrator creates accounts on the Users page, or with "
                "`python -m scripts.manage_users create <name> --role admin` on the server."
            )
    return session


# ---------------------------------------------------------------- customers


def _all_customers(api: Api) -> list[dict]:
    return api.get("/v1/customers", {"limit": 500})["customers"]


def _go(view: str, customer_id: str | None = None) -> None:
    st.session_state["crm_view_next"] = view
    if customer_id:
        st.session_state["crm_customer_next"] = customer_id
    st.rerun()


def _customer_fields(prefix: str, defaults: dict, options: dict, disabled: bool = False) -> dict:
    """The entry fields, shared by the new-customer and edit forms."""
    regions = list(options["regions"])
    if defaults.get("region") and defaults["region"] not in regions:
        regions.append(defaults["region"])
    segments = list(options["segments"])

    def key(name: str) -> str:
        return f"{prefix}_{name}"

    values: dict[str, Any] = {}
    top1, top2, top3 = st.columns([2, 1, 1])
    values["customer_name"] = top1.text_input(
        "Name", value=defaults.get("customer_name", ""), max_chars=120, key=key("name"), disabled=disabled
    )
    values["segment"] = top2.selectbox(
        "Segment",
        segments,
        index=segments.index(defaults["segment"]) if defaults.get("segment") in segments else 0,
        key=key("segment"),
        disabled=disabled,
    )
    values["region"] = top3.selectbox(
        "Region",
        regions,
        index=regions.index(defaults["region"]) if defaults.get("region") in regions else 0,
        key=key("region"),
        disabled=disabled,
        accept_new_options=True,
    )
    a1, a2, a3, a4 = st.columns(4)
    values["licensed_seats"] = a1.number_input(
        "Licensed seats", min_value=1, step=1, value=int(defaults.get("licensed_seats", 25)),
        key=key("seats"), disabled=disabled,
    )
    values["active_seat_ratio_30d"] = a2.number_input(
        "Active seat ratio (0–1)", min_value=0.0, max_value=1.0, step=0.05,
        value=float(defaults.get("active_seat_ratio_30d", 0.5)), key=key("ratio"), disabled=disabled,
    )
    values["champion_count"] = a3.number_input(
        "Champions", min_value=0, step=1, value=int(defaults.get("champion_count", 1)),
        key=key("champions"), disabled=disabled,
    )
    values["tenure_months"] = a4.number_input(
        "Tenure (months)", min_value=0, step=1, value=int(defaults.get("tenure_months", 0)),
        key=key("tenure"), disabled=disabled,
    )
    b1, b2, b3, b4 = st.columns(4)
    values["monthly_revenue"] = b1.number_input(
        "Monthly revenue", min_value=0.0, step=100.0, value=float(defaults.get("monthly_revenue", 0.0)),
        key=key("revenue"), disabled=disabled,
    )
    values["logins_30d"] = b2.number_input(
        "Logins (30 days)", min_value=0, step=1, value=int(defaults.get("logins_30d", 0)),
        key=key("logins"), disabled=disabled,
    )
    values["usage_change_pct"] = b3.number_input(
        "Usage change %", min_value=-100.0, step=1.0, value=float(defaults.get("usage_change_pct", 0.0)),
        key=key("usage"), disabled=disabled,
    )
    values["nps"] = b4.number_input(
        "NPS (−100 to 100)", min_value=-100, max_value=100, step=1, value=int(defaults.get("nps", 0)),
        key=key("nps"), disabled=disabled,
    )
    c1, c2, c3, c4 = st.columns(4)
    values["days_to_renewal"] = c1.number_input(
        "Days to renewal", min_value=0, max_value=366, step=1,
        value=int(defaults.get("days_to_renewal", 180)), key=key("renewal"), disabled=disabled,
    )
    values["support_tickets_90d"] = c2.number_input(
        "Support tickets (90 days)", min_value=0, step=1,
        value=int(defaults.get("support_tickets_90d", 0)), key=key("tickets"), disabled=disabled,
    )
    values["payment_failures_90d"] = c3.number_input(
        "Payment failures (90 days)", min_value=0, step=1,
        value=int(defaults.get("payment_failures_90d", 0)), key=key("failures"), disabled=disabled,
    )
    with c4:
        st.write("")
        values["onboarding_complete"] = st.checkbox(
            "Onboarding complete", value=bool(defaults.get("onboarding_complete", False)),
            key=key("onboarding"), disabled=disabled,
        )
    values["customer_notes"] = st.text_area(
        "Notes", value=defaults.get("customer_notes", ""), max_chars=2000, key=key("notes"),
        disabled=disabled,
    )
    return values


def _directory(api: Api) -> None:
    query = st.text_input("Search by ID or name", placeholder="CUST-0042 or a name", key="crm_search")
    result = api.get("/v1/customers", {"q": query, "limit": 500})
    customers = result["customers"]
    st.caption(f"{result['total']} customers" + (f" match “{query}”" if query else ""))
    if not customers:
        st.info("No customers match that search.")
        return
    frame = pd.DataFrame(customers).rename(
        columns={
            "customer_id": "ID",
            "customer_name": "Name",
            "segment": "Segment",
            "region": "Region",
            "monthly_revenue": "Monthly revenue",
            "licensed_seats": "Seats",
            "days_to_renewal": "Renewal days",
            "snapshot_date": "Updated",
        }
    )
    st.dataframe(frame, use_container_width=True, hide_index=True)
    left, right = st.columns([3, 1])
    choice = left.selectbox(
        "Open a record",
        customers,
        format_func=customer_label,
        key="crm_directory_choice",
        label_visibility="collapsed",
    )
    if right.button("Open record", use_container_width=True) and choice:
        _go("Customer record", choice["customer_id"])


def _profile_tab(api: Api, session: Session, customer_id: str, profile: dict, options: dict) -> None:
    derived = st.columns(4)
    derived[0].metric("Engagement score", f"{profile['engagement_score']:.2f}")
    derived[1].metric("Renewal urgency", f"{profile['renewal_urgency']:.2f}")
    derived[2].metric("Support ticket rate", f"{profile['support_ticket_rate']:.2f}")
    derived[3].metric("Revenue at risk", f"${profile['revenue_at_risk']:,.0f}")
    st.caption("These four are computed from the fields below each time the record is saved.")
    with st.form(f"edit_{customer_id}"):
        values = _customer_fields(f"edit_{customer_id}", profile, options, disabled=not session.can_edit)
        submitted = st.form_submit_button("Save changes", type="primary", disabled=not session.can_edit)
    if not session.can_edit:
        st.caption("Your role can read records but not change them.")
    if submitted:
        try:
            changed = api.send("PUT", f"/v1/customers/{customer_id}", values)["changed"]
        except Exception as exc:  # noqa: BLE001
            st.error(error_text(exc))
            return
        if changed:
            _flash("Saved: " + ", ".join(FIELD_LABELS.get(name, name) for name in changed) + ".")
        else:
            _flash("Nothing was different, so nothing was saved.")
        st.rerun()


def _contacts_tab(api: Api, session: Session, customer_id: str) -> None:
    contacts = api.get(f"/v1/customers/{customer_id}/contacts")
    if not contacts:
        st.info("No contacts yet.")
    for contact in contacts:
        title = contact["name"] + (" · primary" if contact["is_primary"] else "")
        with st.expander(title, expanded=False):
            details = [contact["title"], contact["email"], contact["phone"]]
            st.write(" · ".join(part for part in details if part) or "No details yet.")
            if contact["notes"]:
                st.caption(contact["notes"])
            st.caption(f"Last changed by {contact['updated_by']} at {contact['updated_at']}")
            if not session.can_edit:
                continue
            with st.form(f"contact_{contact['id']}"):
                fields = _contact_fields(f"contact_{contact['id']}", contact)
                save, remove = st.columns([1, 1])
                saved = save.form_submit_button("Save contact")
                confirm = remove.checkbox("Delete this contact", key=f"contact_delete_{contact['id']}")
                removed = remove.form_submit_button("Delete")
            try:
                if saved:
                    api.send("PUT", f"/v1/contacts/{contact['id']}", fields)
                    _flash(f"Saved {fields['name']}.")
                    st.rerun()
                if removed and confirm:
                    api.send("DELETE", f"/v1/contacts/{contact['id']}")
                    _flash(f"Deleted {contact['name']}.")
                    st.rerun()
                if removed and not confirm:
                    st.warning("Tick “Delete this contact” first.")
            except httpx.HTTPError as exc:
                st.error(error_text(exc))
    if session.can_edit:
        st.markdown("#### Add a contact")
        with st.form(f"new_contact_{customer_id}", clear_on_submit=True):
            fields = _contact_fields(f"new_contact_{customer_id}", {})
            added = st.form_submit_button("Add contact", type="primary")
        if added:
            try:
                api.send("POST", f"/v1/customers/{customer_id}/contacts", fields)
            except Exception as exc:  # noqa: BLE001
                st.error(error_text(exc))
            else:
                _flash(f"Added {fields['name']}.")
                st.rerun()


def _contact_fields(prefix: str, defaults: dict) -> dict:
    left, right = st.columns(2)
    return {
        "name": left.text_input("Name", value=defaults.get("name", ""), max_chars=120, key=f"{prefix}_name"),
        "title": right.text_input(
            "Job title", value=defaults.get("title", ""), max_chars=120, key=f"{prefix}_title"
        ),
        "email": left.text_input(
            "Email", value=defaults.get("email", ""), max_chars=200, key=f"{prefix}_email"
        ),
        "phone": right.text_input(
            "Phone", value=defaults.get("phone", ""), max_chars=40, key=f"{prefix}_phone"
        ),
        "is_primary": st.checkbox(
            "Primary contact", value=bool(defaults.get("is_primary", False)), key=f"{prefix}_primary"
        ),
        "notes": st.text_input(
            "Notes", value=defaults.get("notes", ""), max_chars=1000, key=f"{prefix}_notes"
        ),
    }


def _follow_up_line(item: dict) -> str:
    who = f" with {item['contact_name']}" if item.get("contact_name") else ""
    return f"**{item['occurred_on']} · {FOLLOW_UP_KINDS.get(item['kind'], item['kind'])}{who}**"


def _next_step_status(item: dict) -> str:
    if not item.get("next_step"):
        return ""
    if item.get("next_step_done_at"):
        return f"Next step done by {item['next_step_done_by']}: {item['next_step']}"
    due = f" (due {item['next_step_due']})" if item.get("next_step_due") else ""
    return f"Next step{due}: {item['next_step']}"


def _follow_ups_tab(api: Api, session: Session, customer_id: str) -> None:
    if session.can_edit:
        contacts = api.get(f"/v1/customers/{customer_id}/contacts")
        with st.form(f"new_follow_up_{customer_id}", clear_on_submit=True):
            st.markdown("#### Log a follow-up")
            k1, k2, k3 = st.columns([1, 1, 2])
            kind = k1.selectbox("Type", list(FOLLOW_UP_KINDS), format_func=FOLLOW_UP_KINDS.get)
            occurred_on = k2.date_input("Date", value=date.today(), max_value=date.today())
            contact = k3.selectbox(
                "Contact (optional)",
                [None, *contacts],
                format_func=lambda item: "—" if item is None else item["name"],
            )
            summary = st.text_area("What happened", max_chars=2000)
            outcome = st.text_input("Outcome (optional)", max_chars=1000)
            n1, n2 = st.columns([3, 1])
            next_step = n1.text_input("Next step (optional)", max_chars=500)
            next_step_due = n2.date_input("Due", value=None, min_value=date.today())
            submitted = st.form_submit_button("Save follow-up", type="primary")
        if submitted:
            payload = {
                "kind": kind,
                "occurred_on": occurred_on.isoformat(),
                "summary": summary,
                "outcome": outcome,
                "contact_id": contact["id"] if contact else None,
                "next_step": next_step,
                "next_step_due": next_step_due.isoformat() if next_step_due else None,
            }
            try:
                api.send("POST", f"/v1/customers/{customer_id}/follow-ups", payload)
            except Exception as exc:  # noqa: BLE001
                st.error(error_text(exc))
            else:
                _flash("Follow-up saved.")
                st.rerun()

    follow_ups = api.get(f"/v1/customers/{customer_id}/follow-ups")
    st.markdown(f"#### Timeline ({len(follow_ups)})")
    if not follow_ups:
        st.info("No follow-ups recorded for this customer yet.")
    for item in follow_ups:
        with st.container(border=True):
            st.markdown(_follow_up_line(item))
            st.write(item["summary"])
            if item["outcome"]:
                st.write(f"Outcome: {item['outcome']}")
            status = _next_step_status(item)
            if status:
                st.write(status)
            open_step = item["next_step"] and not item["next_step_done_at"]
            if open_step and session.can_edit:
                if st.button("Mark next step done", key=f"done_{item['id']}"):
                    try:
                        api.send("POST", f"/v1/follow-ups/{item['id']}/complete")
                    except Exception as exc:  # noqa: BLE001
                        st.error(error_text(exc))
                    else:
                        _flash("Next step marked done.")
                        st.rerun()
            st.caption(f"Logged by {item['created_by']} at {item['created_at']}")


def _history_tab(api: Api, customer_id: str) -> None:
    history = api.get(f"/v1/customers/{customer_id}/history")
    if not history:
        st.info(
            "No changes recorded. This record is exactly as the initial data load created it."
        )
        return
    for entry in history:
        source = "import" if entry["source"] == "import" else "form"
        batch = f" (batch {entry['import_batch_id']})" if entry.get("import_batch_id") else ""
        st.markdown(
            f"**{entry['changed_at']}** · {entry['action']} by {entry['changed_by']} via {source}{batch}"
        )
        rows = [
            {"Field": FIELD_LABELS.get(name, name), "Before": _show(old), "After": _show(new)}
            for name, (old, new) in entry["changes"].items()
        ]
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


def _show(value: Any) -> str:
    return "—" if value is None or value == "" else str(value)


def _record(api: Api, session: Session) -> None:
    customers = _all_customers(api)
    if not customers:
        st.info("There are no customers yet. Add one under New customer or Import.")
        return
    ids = [customer["customer_id"] for customer in customers]
    by_id = {customer["customer_id"]: customer for customer in customers}
    if st.session_state.get("crm_customer_id") not in by_id:
        st.session_state["crm_customer_id"] = ids[0]
    customer_id = st.selectbox(
        "Customer", ids, format_func=lambda value: customer_label(by_id[value]), key="crm_customer_id"
    )
    profile = api.get(f"/v1/customers/{customer_id}")
    options = api.get("/v1/customers/options")
    st.subheader(customer_label(profile))
    profile_tab, contacts_tab, follow_ups_tab, history_tab = st.tabs(
        ["Profile", "Contacts", "Follow-ups", "Change history"]
    )
    with profile_tab:
        _profile_tab(api, session, customer_id, profile, options)
    with contacts_tab:
        _contacts_tab(api, session, customer_id)
    with follow_ups_tab:
        _follow_ups_tab(api, session, customer_id)
    with history_tab:
        _history_tab(api, customer_id)


def _new_customer(api: Api, session: Session) -> None:
    if not session.can_edit:
        st.info("Your role can read records but not add them.")
        return
    options = api.get("/v1/customers/options")
    with st.form("new_customer"):
        customer_id = st.text_input(
            "Customer ID (optional)",
            max_chars=32,
            help="Leave empty to get the next CUST-number. Letters, digits, - and _ only.",
        )
        values = _customer_fields("new_customer", {}, options)
        submitted = st.form_submit_button("Create customer", type="primary")
    if submitted:
        try:
            created = api.send("POST", "/v1/customers", {**values, "customer_id": customer_id or None})
        except Exception as exc:  # noqa: BLE001
            st.error(error_text(exc))
            return
        _flash(f"Created {created['customer_id']}.")
        _go("Customer record", created["customer_id"])


def _import(api: Api, session: Session) -> None:
    st.write(
        "Upload a CSV file with one customer per row. Rows whose ID already exists are updated; "
        "new IDs are added. If any row is wrong, nothing is loaded."
    )
    st.download_button(
        "Download a template",
        data=api.text("/v1/customers/import-template"),
        file_name="customer_import_template.csv",
        mime="text/csv",
    )
    if session.can_edit:
        # A new key after each import gives an empty uploader again.
        uploader_key = f"crm_import_file_{st.session_state.get('crm_import_round', 0)}"
        uploaded = st.file_uploader("CSV file", type=["csv"], key=uploader_key)
        if uploaded is not None:
            try:
                content = uploaded.getvalue().decode("utf-8-sig")
            except UnicodeDecodeError:
                st.error("The file is not UTF-8 text. Save it as CSV UTF-8 and upload again.")
                content = None
            if content is not None:
                request = {"filename": uploaded.name, "content": content}
                try:
                    preview = api.send("POST", "/v1/customers/import", {**request, "dry_run": True})
                except Exception as exc:  # noqa: BLE001
                    st.error(error_text(exc))
                else:
                    p1, p2, p3 = st.columns(3)
                    p1.metric("New customers", len(preview["created"]))
                    p2.metric("Updated", len(preview["updated"]))
                    p3.metric("Unchanged", len(preview["unchanged"]))
                    changing = len(preview["created"]) + len(preview["updated"])
                    if changing == 0:
                        st.info("The file is valid, and every row already matches what is stored.")
                    elif st.button(f"Import {changing} rows", type="primary"):
                        try:
                            result = api.send(
                                "POST", "/v1/customers/import", {**request, "dry_run": False}
                            )
                        except Exception as exc:  # noqa: BLE001
                            st.error(error_text(exc))
                        else:
                            _flash(
                                f"Imported batch {result['import_batch_id']}: "
                                f"{len(result['created'])} new, {len(result['updated'])} updated."
                            )
                            st.session_state["crm_import_round"] = (
                                st.session_state.get("crm_import_round", 0) + 1
                            )
                            st.rerun()
    else:
        st.info("Your role can read records but not import them.")

    batches = api.get("/v1/customers/imports")
    st.markdown("#### Past imports")
    if not batches:
        st.caption("No files have been imported yet.")
        return
    frame = pd.DataFrame(batches).rename(
        columns={
            "id": "Batch",
            "filename": "File",
            "row_count": "Rows",
            "created_count": "New",
            "updated_count": "Updated",
            "unchanged_count": "Unchanged",
            "imported_by": "By",
            "imported_at": "At",
        }
    )
    st.dataframe(
        frame[["Batch", "File", "Rows", "New", "Updated", "Unchanged", "By", "At"]],
        use_container_width=True,
        hide_index=True,
    )
    st.caption("The uploaded file is stored with each batch, so every imported value can be traced.")


def customers_page(api: Api, session: Session, demo_account: bool) -> None:
    st.title("Customers")
    st.caption("Add, edit and import customer records, and keep contacts and follow-ups with them.")
    demo_notice(demo_account)
    if "crm_view_next" in st.session_state:
        st.session_state["crm_view"] = st.session_state.pop("crm_view_next")
    if "crm_customer_next" in st.session_state:
        st.session_state["crm_customer_id"] = st.session_state.pop("crm_customer_next")
    view = st.segmented_control(
        "View", VIEWS, default=VIEWS[0], key="crm_view", label_visibility="collapsed"
    ) or VIEWS[0]
    _show_flash()
    if view == "Directory":
        _directory(api)
    elif view == "Customer record":
        _record(api, session)
    elif view == "New customer":
        _new_customer(api, session)
    else:
        _import(api, session)


# --------------------------------------------------------------- follow-ups


def follow_ups_page(api: Api, session: Session) -> None:
    st.title("Follow-ups")
    st.caption("Next steps that are still open, across all customers. Soonest due first.")
    _show_flash()
    open_steps = api.get("/v1/follow-ups/open")
    today = date.today().isoformat()
    overdue = [item for item in open_steps if item["next_step_due"] and item["next_step_due"] < today]
    m1, m2 = st.columns(2)
    m1.metric("Open next steps", len(open_steps))
    m2.metric("Overdue", len(overdue))
    if not open_steps:
        st.info("Nothing is waiting. Log a follow-up with a next step on a customer record.")
        return
    for item in open_steps:
        with st.container(border=True):
            left, right = st.columns([5, 1])
            due = item["next_step_due"]
            flag = "🔴 overdue · " if due and due < today else ""
            left.markdown(
                f"**{item['next_step']}**  \n{flag}"
                + (f"due {due} · " if due else "no due date · ")
                + customer_label(item)
            )
            left.caption(
                f"From the {FOLLOW_UP_KINDS.get(item['kind'], item['kind']).lower()} on "
                f"{item['occurred_on']} logged by {item['created_by']}: {item['summary']}"
            )
            if session.can_edit and right.button("Done", key=f"open_done_{item['id']}"):
                try:
                    api.send("POST", f"/v1/follow-ups/{item['id']}/complete")
                except Exception as exc:  # noqa: BLE001
                    st.error(error_text(exc))
                else:
                    _flash("Next step marked done.")
                    st.rerun()


# -------------------------------------------------------------------- users


def users_page(api: Api, session: Session) -> None:
    st.title("Users")
    st.caption("Who can sign in, and what they can do.")
    _show_flash()
    users = api.get("/v1/users")
    frame = pd.DataFrame(users).rename(
        columns={
            "username": "Username",
            "display_name": "Name",
            "role": "Role",
            "active": "Active",
            "created_at": "Created",
        }
    )
    st.dataframe(frame, use_container_width=True, hide_index=True)
    st.caption("viewer: read only · editor: add and change records · admin: also manage users")

    create, change = st.columns(2)
    with create:
        st.markdown("#### Add a user")
        with st.form("new_user", clear_on_submit=True):
            username = st.text_input("Username", max_chars=32, help="3–32: a–z, 0–9, . _ -")
            display_name = st.text_input("Name", max_chars=80)
            role = st.selectbox("Role", ["viewer", "editor", "admin"])
            password = st.text_input("Password (10+ characters)", type="password")
            added = st.form_submit_button("Add user", type="primary")
        if added:
            try:
                api.send(
                    "POST",
                    "/v1/users",
                    {
                        "username": username,
                        "display_name": display_name or username,
                        "role": role,
                        "password": password,
                    },
                )
            except Exception as exc:  # noqa: BLE001
                st.error(error_text(exc))
            else:
                _flash(f"Added {username.strip().lower()}.")
                st.rerun()
    with change:
        st.markdown("#### Change a user")
        editable = [user for user in users if user["username"] != "demo"]
        if not editable:
            st.caption("No accounts to change.")
            return
        with st.form("change_user", clear_on_submit=True):
            target = st.selectbox(
                "User", editable, format_func=lambda user: f"{user['username']} ({user['role']})"
            )
            new_role = st.selectbox("Role", ["keep", "viewer", "editor", "admin"])
            new_state = st.selectbox("Sign-in", ["keep", "allowed", "blocked"])
            new_password = st.text_input("New password (optional)", type="password")
            changed = st.form_submit_button("Apply")
        if changed and target:
            payload: dict[str, Any] = {}
            if new_role != "keep":
                payload["role"] = new_role
            if new_state != "keep":
                payload["active"] = new_state == "allowed"
            if new_password:
                payload["password"] = new_password
            if not payload:
                st.info("Nothing to change.")
                return
            try:
                api.send("PATCH", f"/v1/users/{target['username']}", payload)
            except Exception as exc:  # noqa: BLE001
                st.error(error_text(exc))
            else:
                _flash(f"Updated {target['username']}.")
                st.rerun()
    if session.username == "demo":
        st.caption("The demo account cannot manage users.")
