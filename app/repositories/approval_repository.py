"""Persistence for approval requests, their event trail, notifications and webhook messages.

Methods that change something take the caller's connection, so a state change, its event
and the notifications it causes are written together or not at all.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from app.models.approvals import Approval, ApprovalEvent, Delivery, Notification
from app.repositories.database import Database

_TICKET_COLUMNS = """
    t.id, t.analysis_id, t.customer_id, t.title, t.body, t.status, t.requested_by, t.created_at,
    t.decided_by, t.decided_at, t.decision_note, t.completed_by, t.completed_at, t.completion_note
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _table_exists(connection: sqlite3.Connection, name: str) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
        ).fetchone()
        is not None
    )


class ApprovalRepository:
    def __init__(self, database: Database):
        self.database = database

    # ------------------------------------------------------------- tickets

    def _select(self, connection: sqlite3.Connection, where: str, params: tuple, tail: str = "") -> list[Approval]:
        # The customer table is built by the ETL run, so it can be missing on an empty database.
        if _table_exists(connection, "customer_current_features"):
            name, join = (
                "COALESCE(c.customer_name, '')",
                "LEFT JOIN customer_current_features c ON c.customer_id = t.customer_id",
            )
        else:
            name, join = "''", ""
        rows = connection.execute(
            f"SELECT {_TICKET_COLUMNS}, {name} AS customer_name FROM retention_tickets t {join} "
            f"WHERE {where} {tail}",
            params,
        ).fetchall()
        return [Approval(**dict(row)) for row in rows]

    def get(self, ticket_id: int, connection: sqlite3.Connection | None = None) -> Approval | None:
        if connection is None:
            with self.database.connect() as own:
                return self.get(ticket_id, own)
        found = self._select(connection, "t.id = ?", (ticket_id,))
        if not found:
            return None
        ticket = found[0]
        ticket.events = [
            ApprovalEvent(**dict(row))
            for row in connection.execute(
                "SELECT event, actor, note, created_at FROM ticket_events WHERE ticket_id = ? ORDER BY id",
                (ticket_id,),
            )
        ]
        return ticket

    def list(
        self,
        *,
        statuses: tuple[str, ...] | None = None,
        customer_id: str | None = None,
        limit: int = 200,
    ) -> list[Approval]:
        where, params = ["1 = 1"], []
        if statuses:
            where.append(f"t.status IN ({', '.join('?' for _ in statuses)})")
            params.extend(statuses)
        if customer_id:
            where.append("t.customer_id = ?")
            params.append(customer_id)
        params.append(limit)
        with self.database.connect() as connection:
            return self._select(
                connection, " AND ".join(where), tuple(params), "ORDER BY t.id DESC LIMIT ?"
            )

    def pending_for_customer(self, connection: sqlite3.Connection, customer_id: str) -> int | None:
        row = connection.execute(
            "SELECT id FROM retention_tickets WHERE customer_id = ? AND status = 'pending_approval' "
            "ORDER BY id LIMIT 1",
            (customer_id,),
        ).fetchone()
        return int(row["id"]) if row else None

    def insert(
        self,
        connection: sqlite3.Connection,
        *,
        analysis_id: str,
        customer_id: str,
        title: str,
        body: str,
        requested_by: str,
    ) -> int:
        cursor = connection.execute(
            """
            INSERT INTO retention_tickets
                (analysis_id, customer_id, title, body, status, requested_by, created_at)
            VALUES (?, ?, ?, ?, 'pending_approval', ?, ?)
            """,
            (analysis_id, customer_id, title, body, requested_by, now()),
        )
        return int(cursor.lastrowid)

    def move(
        self,
        connection: sqlite3.Connection,
        ticket_id: int,
        *,
        from_status: str,
        to_status: str,
        fields: dict[str, str],
    ) -> bool:
        """Change the status only if it is still `from_status`. False means someone got there first."""
        assignments = ", ".join(f"{name} = ?" for name in fields)
        cursor = connection.execute(
            f"UPDATE retention_tickets SET status = ?, {assignments} WHERE id = ? AND status = ?",
            (to_status, *fields.values(), ticket_id, from_status),
        )
        return cursor.rowcount == 1

    def add_event(
        self, connection: sqlite3.Connection, ticket_id: int, event: str, actor: str, note: str = ""
    ) -> None:
        connection.execute(
            "INSERT INTO ticket_events(ticket_id, event, actor, note, created_at) VALUES (?, ?, ?, ?, ?)",
            (ticket_id, event, actor, note, now()),
        )

    # ------------------------------------------------------- notifications

    def add_notification(
        self,
        connection: sqlite3.Connection,
        *,
        recipient: str,
        kind: str,
        title: str,
        body: str,
        ticket_id: int | None,
        customer_id: str,
    ) -> None:
        connection.execute(
            """
            INSERT INTO notifications(recipient, kind, title, body, ticket_id, customer_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (recipient, kind, title, body, ticket_id, customer_id, now()),
        )

    def list_notifications(
        self, recipient: str, *, unread_only: bool = False, limit: int = 100
    ) -> list[Notification]:
        unread = "AND n.read_at IS NULL" if unread_only else ""
        with self.database.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT n.id, n.recipient, n.kind, n.title, n.body, n.ticket_id, n.customer_id,
                       n.created_at, n.read_at, t.status AS ticket_status
                FROM notifications n
                LEFT JOIN retention_tickets t ON t.id = n.ticket_id
                WHERE n.recipient = ? {unread}
                ORDER BY n.read_at IS NOT NULL, n.id DESC
                LIMIT ?
                """,
                (recipient, limit),
            ).fetchall()
        return [Notification(**dict(row)) for row in rows]

    def unread_count(self, recipient: str) -> int:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS count FROM notifications WHERE recipient = ? AND read_at IS NULL",
                (recipient,),
            ).fetchone()
        return int(row["count"])

    def mark_read(self, recipient: str, notification_id: int | None = None) -> int:
        """Mark one notification, or all of them, read. Only the recipient's own rows change."""
        with self.database.connect() as connection:
            if notification_id is None:
                cursor = connection.execute(
                    "UPDATE notifications SET read_at = ? WHERE recipient = ? AND read_at IS NULL",
                    (now(), recipient),
                )
            else:
                cursor = connection.execute(
                    "UPDATE notifications SET read_at = COALESCE(read_at, ?) WHERE id = ? AND recipient = ?",
                    (now(), notification_id, recipient),
                )
            return cursor.rowcount

    # ---------------------------------------------------- webhook messages

    def queue_delivery(
        self, connection: sqlite3.Connection, *, ticket_id: int | None, event: str, message: str
    ) -> None:
        connection.execute(
            "INSERT INTO notification_deliveries(ticket_id, event, message, created_at) VALUES (?, ?, ?, ?)",
            (ticket_id, event, message, now()),
        )

    def claim_queued_deliveries(self) -> list[Delivery]:
        """Take the queued messages. Each one is claimed at most once, whoever asks."""
        claimed: list[Delivery] = []
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT id FROM notification_deliveries WHERE status = 'queued' ORDER BY id"
            ).fetchall()
            for row in rows:
                cursor = connection.execute(
                    "UPDATE notification_deliveries SET status = 'sending' WHERE id = ? AND status = 'queued'",
                    (row["id"],),
                )
                if cursor.rowcount == 1:
                    full = connection.execute(
                        "SELECT * FROM notification_deliveries WHERE id = ?", (row["id"],)
                    ).fetchone()
                    claimed.append(Delivery(**dict(full)))
        return claimed

    def finish_delivery(self, delivery_id: int, *, sent: bool, error: str = "") -> None:
        with self.database.connect() as connection:
            connection.execute(
                "UPDATE notification_deliveries SET status = ?, error = ?, finished_at = ? WHERE id = ?",
                ("sent" if sent else "failed", error[:500], now(), delivery_id),
            )

    def list_deliveries(self, limit: int = 50) -> list[Delivery]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM notification_deliveries ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [Delivery(**dict(row)) for row in rows]
