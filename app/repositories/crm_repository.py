"""Persistence for records attached to customers: change history, imports, contacts, follow-ups."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime

from app.models.crm import Contact, CustomerChange, FollowUp, ImportBatch
from app.repositories.database import Database


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class CrmRepository:
    def __init__(self, database: Database):
        self.database = database

    # ------------------------------------------------- change history, imports

    def add_change(
        self,
        connection: sqlite3.Connection,
        *,
        customer_id: str,
        action: str,
        source: str,
        changes: dict[str, list],
        changed_by: str,
        import_batch_id: int | None = None,
    ) -> None:
        connection.execute(
            """
            INSERT INTO customer_changes
                (customer_id, action, source, import_batch_id, changes, changed_by, changed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (customer_id, action, source, import_batch_id, json.dumps(changes), changed_by, _now()),
        )

    def list_changes(self, customer_id: str, limit: int = 100) -> list[CustomerChange]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM customer_changes WHERE customer_id = ? ORDER BY id DESC LIMIT ?",
                (customer_id, limit),
            ).fetchall()
        return [
            CustomerChange.model_validate({**dict(row), "changes": json.loads(row["changes"])})
            for row in rows
        ]

    def add_import_batch(
        self,
        connection: sqlite3.Connection,
        *,
        filename: str,
        content_sha256: str,
        raw_content: str,
        row_count: int,
        created_count: int,
        updated_count: int,
        unchanged_count: int,
        imported_by: str,
    ) -> int:
        cursor = connection.execute(
            """
            INSERT INTO import_batches
                (filename, content_sha256, raw_content, row_count, created_count,
                 updated_count, unchanged_count, imported_by, imported_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                filename,
                content_sha256,
                raw_content,
                row_count,
                created_count,
                updated_count,
                unchanged_count,
                imported_by,
                _now(),
            ),
        )
        return int(cursor.lastrowid)

    def list_import_batches(self, limit: int = 50) -> list[ImportBatch]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT id, filename, content_sha256, row_count, created_count, updated_count,
                       unchanged_count, imported_by, imported_at
                FROM import_batches ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [ImportBatch.model_validate(dict(row)) for row in rows]

    def get_import_content(self, batch_id: int) -> tuple[str, str] | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT filename, raw_content FROM import_batches WHERE id = ?", (batch_id,)
            ).fetchone()
        return (row["filename"], row["raw_content"]) if row else None

    # ------------------------------------------------------------ contacts

    @staticmethod
    def _to_contact(row) -> Contact:
        return Contact.model_validate({**dict(row), "is_primary": bool(row["is_primary"])})

    def list_contacts(self, customer_id: str) -> list[Contact]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM contacts WHERE customer_id = ? ORDER BY is_primary DESC, name",
                (customer_id,),
            ).fetchall()
        return [self._to_contact(row) for row in rows]

    def get_contact(self, contact_id: int) -> Contact | None:
        with self.database.connect() as connection:
            row = connection.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
        return self._to_contact(row) if row else None

    def save_contact(
        self, customer_id: str, fields: dict, username: str, contact_id: int | None = None
    ) -> int:
        now = _now()
        with self.database.connect() as connection:
            if fields["is_primary"]:
                connection.execute(
                    "UPDATE contacts SET is_primary = 0 WHERE customer_id = ?", (customer_id,)
                )
            values = (
                fields["name"],
                fields["title"],
                fields["email"],
                fields["phone"],
                int(fields["is_primary"]),
                fields["notes"],
            )
            if contact_id is None:
                cursor = connection.execute(
                    """
                    INSERT INTO contacts
                        (name, title, email, phone, is_primary, notes, customer_id,
                         created_by, created_at, updated_by, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (*values, customer_id, username, now, username, now),
                )
                return int(cursor.lastrowid)
            connection.execute(
                """
                UPDATE contacts
                SET name = ?, title = ?, email = ?, phone = ?, is_primary = ?, notes = ?,
                    updated_by = ?, updated_at = ?
                WHERE id = ?
                """,
                (*values, username, now, contact_id),
            )
            return contact_id

    def delete_contact(self, contact_id: int) -> None:
        with self.database.connect() as connection:
            connection.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))

    # ----------------------------------------------------------- follow-ups

    _FOLLOW_UP_SELECT = """
        SELECT follow_ups.*,
               COALESCE(contacts.name, '') AS contact_name,
               COALESCE(customers.customer_name, '') AS customer_name
        FROM follow_ups
        LEFT JOIN contacts ON contacts.id = follow_ups.contact_id
        LEFT JOIN customer_current_features AS customers
               ON customers.customer_id = follow_ups.customer_id
    """

    def add_follow_up(self, customer_id: str, fields: dict, username: str) -> int:
        with self.database.connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO follow_ups
                    (customer_id, contact_id, kind, occurred_on, summary, outcome,
                     next_step, next_step_due, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    customer_id,
                    fields["contact_id"],
                    fields["kind"],
                    fields["occurred_on"],
                    fields["summary"],
                    fields["outcome"],
                    fields["next_step"],
                    fields["next_step_due"],
                    username,
                    _now(),
                ),
            )
            return int(cursor.lastrowid)

    def get_follow_up(self, follow_up_id: int) -> FollowUp | None:
        with self.database.connect() as connection:
            row = connection.execute(
                f"{self._FOLLOW_UP_SELECT} WHERE follow_ups.id = ?", (follow_up_id,)
            ).fetchone()
        return FollowUp.model_validate(dict(row)) if row else None

    def list_follow_ups(self, customer_id: str, limit: int = 200) -> list[FollowUp]:
        with self.database.connect() as connection:
            rows = connection.execute(
                f"""
                {self._FOLLOW_UP_SELECT}
                WHERE follow_ups.customer_id = ?
                ORDER BY follow_ups.occurred_on DESC, follow_ups.id DESC LIMIT ?
                """,
                (customer_id, limit),
            ).fetchall()
        return [FollowUp.model_validate(dict(row)) for row in rows]

    def list_open_next_steps(self, limit: int = 200) -> list[FollowUp]:
        with self.database.connect() as connection:
            rows = connection.execute(
                f"""
                {self._FOLLOW_UP_SELECT}
                WHERE follow_ups.next_step != '' AND follow_ups.next_step_done_at IS NULL
                ORDER BY follow_ups.next_step_due IS NULL, follow_ups.next_step_due, follow_ups.id
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [FollowUp.model_validate(dict(row)) for row in rows]

    def complete_next_step(self, follow_up_id: int, username: str) -> None:
        with self.database.connect() as connection:
            connection.execute(
                "UPDATE follow_ups SET next_step_done_at = ?, next_step_done_by = ? WHERE id = ?",
                (_now(), username, follow_up_id),
            )
