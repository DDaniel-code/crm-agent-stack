"""Sign-in: password hashing, sessions and user management.

Passwords are stored as salted scrypt hashes. A session is a random token; only its
SHA-256 is stored, so reading the database does not reveal a usable token.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from app.core.exceptions import (
    AuthenticationError,
    ConflictError,
    DataValidationError,
    PermissionDeniedError,
    RecordNotFoundError,
)
from app.models.crm import MIN_PASSWORD_LENGTH, LoginResponse, User, UserCreate, UserUpdate
from app.repositories.user_repository import UserRepository

DEMO_USERNAME = "demo"
# Two demo people, so one can ask for an approval and the other can decide it.
DEMO_ACCOUNTS: dict[str, tuple[str, str]] = {
    "member": (DEMO_USERNAME, "Demo user"),
    "lead": ("demo-lead", "Demo team lead"),
}
MAX_FAILED_ATTEMPTS = 5
LOCK_MINUTES = 5

_SCRYPT_N, _SCRYPT_R, _SCRYPT_P, _KEY_LENGTH = 2**14, 8, 1, 32


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=_KEY_LENGTH
    )
    encode = lambda raw: base64.b64encode(raw).decode("ascii")  # noqa: E731
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${encode(salt)}${encode(key)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, key_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        salt, expected = base64.b64decode(salt_b64), base64.b64decode(key_b64)
        key = hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=int(n), r=int(r), p=int(p), dklen=len(expected)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(key, expected)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


# Checked when the username does not exist, so that case takes as long as a wrong password.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


class AuthService:
    def __init__(
        self,
        users: UserRepository,
        *,
        session_hours: float = 12.0,
        demo_account: bool = False,
    ):
        self.users = users
        self.session_hours = session_hours
        self.demo_account = demo_account

    # ------------------------------------------------------------ start-up

    def ensure_seed_accounts(self, admin_username: str = "", admin_password: str = "") -> None:
        """Create the configured administrator and, in demo mode, the demo user."""
        if admin_username and admin_password and self.users.get(admin_username) is None:
            self.create_user(
                UserCreate(
                    username=admin_username,
                    display_name="Administrator",
                    role="admin",
                    password=admin_password,
                )
            )
        for username, display_name in DEMO_ACCOUNTS.values():
            demo = self.users.get(username)
            if self.demo_account and demo is None:
                # Nobody knows this password: demo users only enter through demo_login().
                self.users.insert(
                    username, display_name, "editor", hash_password(secrets.token_urlsafe(32))
                )
            elif not self.demo_account and demo is not None and demo.active:
                self.users.update(username, active=0)
                self.users.delete_sessions_for(username)
            elif self.demo_account and demo is not None and not demo.active:
                self.users.update(username, active=1)

    # -------------------------------------------------------------- sign-in

    def login(self, username: str, password: str) -> LoginResponse:
        username = username.strip().lower()
        record = self.users.get_credentials(username)
        if record is None:
            verify_password(password, _DUMMY_HASH)
            raise AuthenticationError("Wrong username or password")
        locked_until = record["locked_until"]
        if locked_until and datetime.fromisoformat(locked_until) > _now():
            raise AuthenticationError("Too many failed attempts. Try again in a few minutes.")
        if not verify_password(password, record["password_hash"]) or not record["active"]:
            attempts = int(record["failed_attempts"]) + 1
            if attempts >= MAX_FAILED_ATTEMPTS:
                lock = (_now() + timedelta(minutes=LOCK_MINUTES)).isoformat(timespec="seconds")
                self.users.update(username, failed_attempts=0, locked_until=lock)
            else:
                self.users.update(username, failed_attempts=attempts)
            raise AuthenticationError("Wrong username or password")
        self.users.update(username, failed_attempts=0, locked_until=None)
        return self._start_session(username)

    def demo_login(self, persona: str = "member") -> LoginResponse:
        if not self.demo_account:
            raise AuthenticationError("The demo account is turned off")
        if persona not in DEMO_ACCOUNTS:
            raise AuthenticationError("There is no such demo account")
        username = DEMO_ACCOUNTS[persona][0]
        demo = self.users.get(username)
        if demo is None or not demo.active:
            raise AuthenticationError("The demo account is not available")
        return self._start_session(username)

    def _start_session(self, username: str) -> LoginResponse:
        token = secrets.token_urlsafe(32)
        expires_at = (_now() + timedelta(hours=self.session_hours)).isoformat(timespec="seconds")
        self.users.add_session(_hash_token(token), username, expires_at)
        user = self.users.get(username)
        assert user is not None
        return LoginResponse(token=token, expires_at=expires_at, user=user)

    def user_for_token(self, token: str) -> User:
        user = self.users.get_session_user(_hash_token(token)) if token else None
        if user is None:
            raise AuthenticationError("Sign in to continue")
        return user

    def logout(self, token: str) -> None:
        self.users.delete_session(_hash_token(token))

    # ------------------------------------------------------ user management

    def list_users(self) -> list[User]:
        return self.users.list()

    def create_user(self, request: UserCreate) -> User:
        if self.users.get(request.username) is not None:
            raise ConflictError(f"User {request.username!r} already exists")
        self.users.insert(
            request.username, request.display_name, request.role, hash_password(request.password)
        )
        user = self.users.get(request.username)
        assert user is not None
        return user

    def update_user(self, username: str, request: UserUpdate) -> User:
        target = self.users.get(username)
        if target is None:
            raise RecordNotFoundError(f"User {username!r} was not found")
        if username == DEMO_USERNAME:
            raise PermissionDeniedError("The demo account is managed by AUTH_DEMO_ACCOUNT")
        fields: dict = {}
        if request.display_name is not None:
            fields["display_name"] = request.display_name
        if request.role is not None:
            fields["role"] = request.role
        if request.active is not None:
            fields["active"] = int(request.active)
        loses_admin = target.role == "admin" and target.active and (
            fields.get("role", "admin") != "admin" or fields.get("active", 1) == 0
        )
        if loses_admin and self.users.count_active_admins() <= 1:
            raise ConflictError("This is the last active administrator")
        if request.password is not None:
            if len(request.password) < MIN_PASSWORD_LENGTH:
                raise DataValidationError(f"Password needs {MIN_PASSWORD_LENGTH}+ characters")
            fields["password_hash"] = hash_password(request.password)
            fields["failed_attempts"] = 0
            fields["locked_until"] = None
        self.users.update(username, **fields)
        if request.password is not None or request.active is False:
            self.users.delete_sessions_for(username)
        updated = self.users.get(username)
        assert updated is not None
        return updated
