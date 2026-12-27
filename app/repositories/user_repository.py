from __future__ import annotations

from datetime import UTC, datetime

from app.models.crm import User
from app.repositories.database import Database


class UserRepository:
    def __init__(self, database: Database):
        self.database = database

    @staticmethod
    def _to_user(row) -> User:
        return User(
            username=row["username"],
            display_name=row["display_name"],
            role=row["role"],
            active=bool(row["active"]),
            created_at=row["created_at"],
        )

    def get(self, username: str) -> User | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE username = ?", (username,)
            ).fetchone()
        return self._to_user(row) if row else None

    def get_credentials(self, username: str) -> dict | None:
        """The stored hash and lock state. Only the auth service should need this."""
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE username = ?", (username,)
            ).fetchone()
        return dict(row) if row else None

    def list(self) -> list[User]:
        with self.database.connect() as connection:
            rows = connection.execute("SELECT * FROM users ORDER BY username").fetchall()
        return [self._to_user(row) for row in rows]

    def count_active_admins(self) -> int:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS n FROM users WHERE role = 'admin' AND active = 1"
            ).fetchone()
        return int(row["n"])

    def insert(self, username: str, display_name: str, role: str, password_hash: str) -> None:
        with self.database.connect() as connection:
            connection.execute(
                "INSERT INTO users(username, display_name, role, password_hash) VALUES (?, ?, ?, ?)",
                (username, display_name, role, password_hash),
            )

    def update(self, username: str, **fields) -> None:
        allowed = {"display_name", "role", "active", "password_hash", "failed_attempts", "locked_until"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Unknown user fields: {sorted(unknown)}")
        if not fields:
            return
        assignments = ", ".join(f"{name} = ?" for name in fields)
        with self.database.connect() as connection:
            connection.execute(
                f"UPDATE users SET {assignments} WHERE username = ?",
                (*fields.values(), username),
            )

    # ------------------------------------------------------------ sessions

    def add_session(self, token_hash: str, username: str, expires_at: str) -> None:
        with self.database.connect() as connection:
            connection.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (_now(),))
            connection.execute(
                "INSERT INTO auth_sessions(token_hash, username, expires_at) VALUES (?, ?, ?)",
                (token_hash, username, expires_at),
            )

    def get_session_user(self, token_hash: str) -> User | None:
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT users.* FROM auth_sessions
                JOIN users ON users.username = auth_sessions.username
                WHERE auth_sessions.token_hash = ? AND auth_sessions.expires_at > ?
                  AND users.active = 1
                """,
                (token_hash, _now()),
            ).fetchone()
        return self._to_user(row) if row else None

    def delete_session(self, token_hash: str) -> None:
        with self.database.connect() as connection:
            connection.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash,))

    def delete_sessions_for(self, username: str) -> None:
        with self.database.connect() as connection:
            connection.execute("DELETE FROM auth_sessions WHERE username = ?", (username,))


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
