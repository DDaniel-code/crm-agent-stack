from pathlib import Path

import pytest

from app.core.exceptions import AuthenticationError, ConflictError, PermissionDeniedError
from app.models.crm import UserCreate, UserUpdate
from app.repositories.database import Database
from app.repositories.user_repository import UserRepository
from app.services.auth_service import (
    DEMO_USERNAME,
    MAX_FAILED_ATTEMPTS,
    AuthService,
    hash_password,
    verify_password,
)

PASSWORD = "a-long-enough-password"


def build(tmp_path: Path, **options) -> AuthService:
    database = Database(tmp_path / "auth.db")
    database.initialize_operational_tables()
    return AuthService(UserRepository(database), **options)


def add(auth: AuthService, username: str, role: str = "editor") -> None:
    auth.create_user(
        UserCreate(username=username, display_name=username, role=role, password=PASSWORD)
    )


def test_password_hash_is_salted_and_verifies() -> None:
    first, second = hash_password(PASSWORD), hash_password(PASSWORD)
    assert first != second
    assert PASSWORD not in first
    assert verify_password(PASSWORD, first)
    assert not verify_password(PASSWORD + "x", first)
    assert not verify_password(PASSWORD, "not-a-hash")


def test_login_issues_a_token_that_resolves_to_the_user(tmp_path: Path) -> None:
    auth = build(tmp_path)
    add(auth, "alice", "admin")
    session = auth.login("  Alice ", PASSWORD)
    assert auth.user_for_token(session.token).username == "alice"
    auth.logout(session.token)
    with pytest.raises(AuthenticationError):
        auth.user_for_token(session.token)


def test_token_is_not_stored_in_clear(tmp_path: Path) -> None:
    auth = build(tmp_path)
    add(auth, "alice")
    session = auth.login("alice", PASSWORD)
    with auth.users.database.connect() as connection:
        stored = [row["token_hash"] for row in connection.execute("SELECT * FROM auth_sessions")]
    assert stored and session.token not in stored


def test_expired_session_is_rejected(tmp_path: Path) -> None:
    auth = build(tmp_path, session_hours=-1)
    add(auth, "alice")
    session = auth.login("alice", PASSWORD)
    with pytest.raises(AuthenticationError):
        auth.user_for_token(session.token)


def test_wrong_password_and_unknown_user_look_the_same(tmp_path: Path) -> None:
    auth = build(tmp_path)
    add(auth, "alice")
    with pytest.raises(AuthenticationError) as wrong:
        auth.login("alice", "nope")
    with pytest.raises(AuthenticationError) as unknown:
        auth.login("nobody", "nope")
    assert str(wrong.value) == str(unknown.value)


def test_repeated_failures_lock_the_account(tmp_path: Path) -> None:
    auth = build(tmp_path)
    add(auth, "alice")
    for _ in range(MAX_FAILED_ATTEMPTS):
        with pytest.raises(AuthenticationError):
            auth.login("alice", "wrong")
    with pytest.raises(AuthenticationError, match="Too many"):
        auth.login("alice", PASSWORD)


def test_disabling_a_user_ends_their_sessions(tmp_path: Path) -> None:
    auth = build(tmp_path)
    add(auth, "root", "admin")
    add(auth, "alice")
    session = auth.login("alice", PASSWORD)
    auth.update_user("alice", UserUpdate(active=False))
    with pytest.raises(AuthenticationError):
        auth.user_for_token(session.token)
    with pytest.raises(AuthenticationError):
        auth.login("alice", PASSWORD)


def test_last_admin_cannot_be_removed(tmp_path: Path) -> None:
    auth = build(tmp_path)
    add(auth, "root", "admin")
    with pytest.raises(ConflictError):
        auth.update_user("root", UserUpdate(role="viewer"))
    with pytest.raises(ConflictError):
        auth.update_user("root", UserUpdate(active=False))
    with pytest.raises(ConflictError):
        add(auth, "root", "admin")


def test_demo_account_follows_the_setting(tmp_path: Path) -> None:
    on = build(tmp_path, demo_account=True)
    on.ensure_seed_accounts()
    session = on.demo_login()
    assert session.user.username == DEMO_USERNAME
    assert session.user.role == "editor"
    with pytest.raises(PermissionDeniedError):
        on.update_user(DEMO_USERNAME, UserUpdate(role="admin"))

    off = AuthService(on.users, demo_account=False)
    off.ensure_seed_accounts()
    with pytest.raises(AuthenticationError):
        off.demo_login()
    with pytest.raises(AuthenticationError):
        off.user_for_token(session.token)


def test_configured_admin_is_created_once(tmp_path: Path) -> None:
    auth = build(tmp_path)
    auth.ensure_seed_accounts("boss", PASSWORD)
    auth.ensure_seed_accounts("boss", "another-long-password")
    assert auth.login("boss", PASSWORD).user.role == "admin"
