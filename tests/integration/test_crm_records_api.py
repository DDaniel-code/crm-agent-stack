"""Sign-in, customer entry and import, contacts and follow-ups through the API."""

from __future__ import annotations

import pandas as pd

from tests.conftest import TEST_PASSWORD, sign_in

NEW_CUSTOMER = {
    "customer_name": "  Linden   Outfitters ",
    "segment": "SMB",
    "region": "EMEA",
    "customer_notes": "",
    "licensed_seats": 40,
    "active_seat_ratio_30d": 0.6,
    "champion_count": 1,
    "tenure_months": 14,
    "monthly_revenue": 1200,
    "logins_30d": 20,
    "usage_change_pct": -10,
    "support_tickets_90d": 7,
    "nps": 20,
    "days_to_renewal": 45,
    "payment_failures_90d": 0,
    "onboarding_complete": True,
}


def csv_of(rows: list[dict]) -> str:
    return pd.DataFrame(rows).to_csv(index=False)


def import_row(customer_id: str, **changes) -> dict:
    row = {"customer_id": customer_id, **NEW_CUSTOMER, "customer_name": f"Imported {customer_id}"}
    row["onboarding_complete"] = 1
    return {**row, **changes}


# ------------------------------------------------------------------ sign-in


def test_everything_but_health_and_sign_in_needs_a_token(api) -> None:
    client = api(role=None)
    assert client.get("/health").status_code == 200
    assert client.get("/v1/auth/config").json() == {"demo_account": False}
    for method, path in [
        ("get", "/v1/customers"),
        ("get", "/v1/customers/high-risk"),
        ("get", "/v1/customers/CUST-0001"),
        ("get", "/v1/operations/dashboard"),
        ("get", "/v1/follow-ups/open"),
        ("get", "/v1/users"),
        ("get", "/v1/auth/me"),
        ("post", "/v1/chat"),
        ("post", "/v1/analysis"),
        ("post", "/v1/feedback"),
        ("post", "/v1/customers"),
        ("post", "/v1/customers/import"),
    ]:
        response = getattr(client, method)(path)
        assert response.status_code == 401, f"{method} {path} -> {response.status_code}"
    assert client.get("/v1/customers", headers={"Authorization": "Bearer made-up"}).status_code == 401
    assert client.post("/v1/auth/demo").status_code == 401


def test_login_logout_round_trip(api) -> None:
    client = api(role=None)
    bad = client.post("/v1/auth/login", json={"username": "eve", "password": "wrong-password"})
    assert bad.status_code == 401
    headers = sign_in(client, "eve")
    assert client.get("/v1/auth/me", headers=headers).json()["role"] == "editor"
    assert client.post("/v1/auth/logout", headers=headers).status_code == 200
    assert client.get("/v1/auth/me", headers=headers).status_code == 401


def test_demo_account_signs_in_without_a_password_when_enabled(api) -> None:
    client = api(role=None, auth_demo_account=True)
    assert client.get("/v1/auth/config").json() == {"demo_account": True}
    session = client.post("/v1/auth/demo").json()
    assert session["user"]["username"] == "demo"
    headers = {"Authorization": f"Bearer {session['token']}"}
    assert client.get("/v1/customers?limit=1", headers=headers).status_code == 200
    assert client.get("/v1/users", headers=headers).status_code == 403


def test_viewer_can_read_but_not_write(api) -> None:
    client = api(role="viewer")
    assert client.get("/v1/customers?limit=2").status_code == 200
    assert client.get("/v1/customers/CUST-0001/contacts").status_code == 200
    assert client.post("/v1/customers", json=NEW_CUSTOMER).status_code == 403
    assert client.put("/v1/customers/CUST-0001", json=NEW_CUSTOMER).status_code == 403
    assert client.post("/v1/customers/CUST-0001/contacts", json={"name": "A"}).status_code == 403
    assert client.post("/v1/feedback", json={}).status_code == 403
    ticket = client.post("/v1/analysis", json={"customer_id": "CUST-0001", "create_ticket": True})
    assert ticket.status_code == 403
    assert client.get("/v1/users").status_code == 403


def test_admin_manages_users(api) -> None:
    client = api(role="admin")
    created = client.post(
        "/v1/users",
        json={"username": "Newbie", "display_name": "New Person", "role": "viewer", "password": TEST_PASSWORD},
    )
    assert created.status_code == 201
    assert created.json()["username"] == "newbie"
    assert "password" not in created.text
    short = client.post(
        "/v1/users", json={"username": "shorty", "display_name": "S", "password": "short"}
    )
    assert short.status_code == 422
    again = client.post(
        "/v1/users", json={"username": "newbie", "display_name": "Again", "password": TEST_PASSWORD}
    )
    assert again.status_code == 409

    newbie = sign_in(client, "newbie")
    assert client.patch("/v1/users/newbie", json={"role": "editor"}).json()["role"] == "editor"
    assert client.patch("/v1/users/newbie", json={"active": False}).status_code == 200
    assert client.get("/v1/auth/me", headers=newbie).status_code == 401
    assert client.patch("/v1/users/ada", json={"role": "viewer"}).status_code == 409
    assert client.patch("/v1/users/ghost", json={"role": "viewer"}).status_code == 404
    listed = client.get("/v1/users").json()
    assert {user["username"] for user in listed} >= {"ada", "eve", "vic", "newbie"}
    assert all("password_hash" not in user for user in listed)


# ---------------------------------------------------------- customer entry


def test_create_customer_assigns_id_computes_features_and_records_history(api) -> None:
    client = api()
    before = client.get("/v1/customers?limit=1").json()["total"]
    created = client.post("/v1/customers", json=NEW_CUSTOMER)
    assert created.status_code == 201, created.text
    customer_id = created.json()["customer_id"]
    assert customer_id.startswith("CUST-")

    profile = client.get(f"/v1/customers/{customer_id}").json()
    assert profile["customer_name"] == "Linden Outfitters"
    assert profile["support_ticket_rate"] == 0.5
    assert profile["renewal_urgency"] == 0.5
    assert profile["revenue_at_risk"] == round(1200 * 12 * (0.35 + 0.65 * 0.5), 2)

    listing = client.get("/v1/customers", params={"q": "linden out"}).json()
    assert [row["customer_id"] for row in listing["customers"]] == [customer_id]
    assert client.get("/v1/customers?limit=1").json()["total"] == before + 1

    history = client.get(f"/v1/customers/{customer_id}/history").json()
    assert len(history) == 1
    assert history[0]["action"] == "created"
    assert history[0]["changed_by"] == "eve"
    assert history[0]["changes"]["licensed_seats"] == [None, 40]

    scored = client.get("/v1/operations/dashboard?limit=1000").json()["customers"]
    assert customer_id in {row["customer_id"] for row in scored}
    analysis = client.post("/v1/analysis", json={"customer_id": customer_id})
    assert analysis.status_code == 200


def test_create_rejects_duplicates_and_bad_values(api) -> None:
    client = api()
    taken = client.post("/v1/customers", json={**NEW_CUSTOMER, "customer_id": "CUST-0001"})
    assert taken.status_code == 409
    for field, value in [
        ("licensed_seats", 0),
        ("active_seat_ratio_30d", 1.5),
        ("nps", 150),
        ("days_to_renewal", 400),
        ("segment", "Galactic"),
        ("region", ""),
    ]:
        response = client.post("/v1/customers", json={**NEW_CUSTOMER, field: value})
        assert response.status_code == 422, f"{field}={value!r} -> {response.status_code}"
    assert client.post("/v1/customers", json={**NEW_CUSTOMER, "customer_id": "x"}).status_code == 422


def test_update_records_only_what_changed(api) -> None:
    client = api()
    customer_id = client.post("/v1/customers", json=NEW_CUSTOMER).json()["customer_id"]
    same = client.put(f"/v1/customers/{customer_id}", json=NEW_CUSTOMER)
    assert same.json()["changed"] == []
    edited = client.put(
        f"/v1/customers/{customer_id}",
        json={**NEW_CUSTOMER, "days_to_renewal": 9, "customer_notes": "asked for a call"},
    )
    assert edited.json()["changed"] == ["customer_notes", "days_to_renewal"]
    profile = client.get(f"/v1/customers/{customer_id}").json()
    assert profile["days_to_renewal"] == 9
    assert profile["renewal_urgency"] == 0.9

    history = client.get(f"/v1/customers/{customer_id}/history").json()
    assert [entry["action"] for entry in history] == ["updated", "created"]
    assert history[0]["changes"] == {
        "customer_notes": ["", "asked for a call"],
        "days_to_renewal": [45, 9],
    }
    assert client.put("/v1/customers/CUST-NOPE", json=NEW_CUSTOMER).status_code == 404


def test_editing_a_seeded_customer_keeps_its_other_values(api) -> None:
    client = api()
    before = client.get("/v1/customers/CUST-0001").json()
    payload = {name: before[name] for name in NEW_CUSTOMER}
    payload["nps"] = 0 if before["nps"] != 0 else 1
    changed = client.put("/v1/customers/CUST-0001", json=payload).json()["changed"]
    assert changed == ["nps"]
    after = client.get("/v1/customers/CUST-0001").json()
    assert {name: after[name] for name in before if name != "nps"} == {
        name: before[name] for name in before if name != "nps"
    }


# -------------------------------------------------------------------- import


def test_import_dry_run_then_load_is_traceable(api) -> None:
    client = api()
    existing = client.get("/v1/customers/CUST-0002").json()
    same_row = {"customer_id": "CUST-0002", **{name: existing[name] for name in NEW_CUSTOMER}}
    same_row["onboarding_complete"] = int(existing["onboarding_complete"])
    content = csv_of(
        [
            import_row("ACME-001"),
            import_row("CUST-0001", nps=-55, licensed_seats="77.0"),
            same_row,
        ]
    )
    before = client.get("/v1/customers?limit=1").json()["total"]

    preview = client.post("/v1/customers/import", json={"filename": "new.csv", "content": content})
    assert preview.status_code == 200, preview.text
    assert preview.json()["dry_run"] is True
    assert preview.json()["created"] == ["ACME-001"]
    assert preview.json()["updated"] == ["CUST-0001"]
    assert preview.json()["unchanged"] == ["CUST-0002"]
    assert client.get("/v1/customers?limit=1").json()["total"] == before
    assert client.get("/v1/customers/imports").json() == []

    loaded = client.post(
        "/v1/customers/import", json={"filename": "new.csv", "content": content, "dry_run": False}
    ).json()
    batch_id = loaded["import_batch_id"]
    assert batch_id is not None
    assert client.get("/v1/customers?limit=1").json()["total"] == before + 1
    assert client.get("/v1/customers/CUST-0001").json()["licensed_seats"] == 77

    history = client.get("/v1/customers/ACME-001/history").json()
    assert history[0]["source"] == "import"
    assert history[0]["import_batch_id"] == batch_id
    assert client.get("/v1/customers/CUST-0002/history").json() == []

    batches = client.get("/v1/customers/imports").json()
    assert batches[0]["id"] == batch_id
    assert (batches[0]["created_count"], batches[0]["updated_count"]) == (1, 1)
    assert client.container.crm_repository.get_import_content(batch_id) == ("new.csv", content)


def test_import_with_any_bad_row_loads_nothing(api) -> None:
    client = api()
    before = client.get("/v1/customers?limit=1").json()["total"]
    content = csv_of(
        [
            import_row("GOOD-001"),
            import_row("BAD-001", nps=500),
            import_row("GOOD-001"),
            import_row("BAD-002", licensed_seats=""),
        ]
    )
    response = client.post(
        "/v1/customers/import", json={"filename": "bad.csv", "content": content, "dry_run": False}
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "line 3: nps" in detail
    assert "line 4: customer_id GOOD-001 appears more than once" in detail
    assert "line 5: licensed_seats" in detail
    assert client.get("/v1/customers?limit=1").json()["total"] == before
    assert client.get("/v1/customers/GOOD-001").status_code == 404

    missing = client.post(
        "/v1/customers/import", json={"filename": "x.csv", "content": "customer_id,segment\nA-001,SMB\n"}
    )
    assert missing.status_code == 422
    assert "Missing required columns" in missing.json()["detail"]


def test_bootstrap_raw_file_is_a_valid_import(api) -> None:
    client = api()
    raw = client.container.settings.raw_current_data_path.read_text(encoding="utf-8")
    preview = client.post("/v1/customers/import", json={"filename": "current.csv", "content": raw})
    assert preview.status_code == 200, preview.text
    assert preview.json()["created"] == []
    assert preview.json()["updated"] == []

    template = client.get("/v1/customers/import-template").text
    checked = client.post("/v1/customers/import", json={"filename": "t.csv", "content": template})
    assert checked.json()["created"] == ["CUST-9001"]


# ------------------------------------------------- contacts and follow-ups


def test_contacts_have_one_primary_and_can_be_removed(api) -> None:
    client = api()
    base = "/v1/customers/CUST-0003/contacts"
    first = client.post(base, json={"name": " Ana  Li ", "email": "ana@example.com", "is_primary": True})
    assert first.status_code == 201
    assert first.json()["name"] == "Ana Li"
    second = client.post(base, json={"name": "Bo Chen", "title": "CFO", "is_primary": True}).json()
    contacts = client.get(base).json()
    assert [(c["name"], c["is_primary"]) for c in contacts] == [("Bo Chen", True), ("Ana Li", False)]

    updated = client.put(f"/v1/contacts/{second['id']}", json={"name": "Bo Chen", "phone": "555 0100"})
    assert updated.json()["phone"] == "555 0100"
    assert updated.json()["updated_by"] == "eve"

    assert client.post(base, json={"name": "X", "email": "not-an-email"}).status_code == 422
    assert client.post("/v1/customers/CUST-NOPE/contacts", json={"name": "X"}).status_code == 404
    assert client.delete(f"/v1/contacts/{first.json()['id']}").status_code == 200
    assert client.delete(f"/v1/contacts/{first.json()['id']}").status_code == 404
    assert [c["name"] for c in client.get(base).json()] == ["Bo Chen"]


def test_follow_ups_track_next_steps(api) -> None:
    client = api()
    contact = client.post("/v1/customers/CUST-0004/contacts", json={"name": "Dee Park"}).json()
    other = client.post("/v1/customers/CUST-0005/contacts", json={"name": "Elsewhere"}).json()
    base = "/v1/customers/CUST-0004/follow-ups"

    call = client.post(
        base,
        json={
            "kind": "call",
            "occurred_on": "2026-12-20",
            "summary": "Walked through the renewal quote.",
            "contact_id": contact["id"],
            "next_step": "Send revised quote",
            "next_step_due": "2026-12-28",
        },
    )
    assert call.status_code == 201, call.text
    assert call.json()["contact_name"] == "Dee Park"
    assert call.json()["created_by"] == "eve"
    note = client.post(base, json={"kind": "note", "occurred_on": "2026-12-22", "summary": "No reply yet."})
    assert note.status_code == 201

    assert [f["kind"] for f in client.get(base).json()] == ["note", "call"]
    open_steps = client.get("/v1/follow-ups/open").json()
    assert [(f["customer_id"], f["next_step"]) for f in open_steps] == [("CUST-0004", "Send revised quote")]
    assert open_steps[0]["customer_name"]

    done = client.post(f"/v1/follow-ups/{call.json()['id']}/complete").json()
    assert done["next_step_done_by"] == "eve"
    assert client.get("/v1/follow-ups/open").json() == []
    assert client.post(f"/v1/follow-ups/{note.json()['id']}/complete").status_code == 422
    assert client.post("/v1/follow-ups/99999/complete").status_code == 404

    wrong_contact = client.post(
        base, json={"kind": "email", "occurred_on": "2026-12-23", "summary": "x", "contact_id": other["id"]}
    )
    assert wrong_contact.status_code == 422
    due_without_step = client.post(
        base, json={"kind": "email", "occurred_on": "2026-12-23", "summary": "x", "next_step_due": "2026-12-30"}
    )
    assert due_without_step.status_code == 422
    assert client.post(base, json={"kind": "fax", "occurred_on": "2026-12-23", "summary": "x"}).status_code == 422

    client.delete(f"/v1/contacts/{contact['id']}")
    kept = client.get(base).json()
    assert len(kept) == 2
    assert kept[1]["contact_id"] is None
