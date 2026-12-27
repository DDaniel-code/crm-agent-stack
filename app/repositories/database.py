from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def initialize_operational_tables(self) -> None:
        with self.connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS session_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS customer_memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id TEXT NOT NULL,
                    memory_type TEXT NOT NULL,
                    content TEXT NOT NULL,
                    importance REAL NOT NULL DEFAULT 0.5,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS predictions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    analysis_id TEXT NOT NULL UNIQUE,
                    customer_id TEXT NOT NULL,
                    probability REAL NOT NULL,
                    risk_band TEXT NOT NULL,
                    model_version TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS retention_tickets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    analysis_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending_approval',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                    -- requested_by, decided_* and completed_* are added by _migrate_tickets.
                );

                CREATE TABLE IF NOT EXISTS feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    analysis_id TEXT NOT NULL,
                    rating INTEGER NOT NULL,
                    comment TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('viewer', 'editor', 'admin')),
                    password_hash TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    failed_attempts INTEGER NOT NULL DEFAULT 0,
                    locked_until TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS auth_sessions (
                    token_hash TEXT PRIMARY KEY,
                    username TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    expires_at TEXT NOT NULL
                );

                -- One row per uploaded file. The file text is kept so every imported
                -- value can be traced back to what was actually uploaded.
                CREATE TABLE IF NOT EXISTS import_batches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    filename TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL,
                    raw_content TEXT NOT NULL,
                    row_count INTEGER NOT NULL,
                    created_count INTEGER NOT NULL,
                    updated_count INTEGER NOT NULL,
                    unchanged_count INTEGER NOT NULL,
                    imported_by TEXT NOT NULL,
                    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                -- Append-only history of customer record changes: who, when, old and new values.
                CREATE TABLE IF NOT EXISTS customer_changes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id TEXT NOT NULL,
                    action TEXT NOT NULL CHECK (action IN ('created', 'updated')),
                    source TEXT NOT NULL CHECK (source IN ('form', 'import')),
                    import_batch_id INTEGER REFERENCES import_batches(id),
                    changes TEXT NOT NULL,
                    changed_by TEXT NOT NULL,
                    changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_customer_changes_customer
                    ON customer_changes(customer_id, id);

                CREATE TABLE IF NOT EXISTS contacts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    email TEXT NOT NULL DEFAULT '',
                    phone TEXT NOT NULL DEFAULT '',
                    is_primary INTEGER NOT NULL DEFAULT 0,
                    notes TEXT NOT NULL DEFAULT '',
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_by TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_contacts_customer ON contacts(customer_id);

                CREATE TABLE IF NOT EXISTS follow_ups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id TEXT NOT NULL,
                    contact_id INTEGER REFERENCES contacts(id) ON DELETE SET NULL,
                    kind TEXT NOT NULL CHECK (kind IN ('call', 'email', 'meeting', 'note')),
                    occurred_on TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    outcome TEXT NOT NULL DEFAULT '',
                    next_step TEXT NOT NULL DEFAULT '',
                    next_step_due TEXT,
                    next_step_done_at TEXT,
                    next_step_done_by TEXT,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_follow_ups_customer ON follow_ups(customer_id, id);

                -- Append-only trail of what happened to an approval request, and who did it.
                CREATE TABLE IF NOT EXISTS ticket_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticket_id INTEGER NOT NULL REFERENCES retention_tickets(id) ON DELETE CASCADE,
                    event TEXT NOT NULL CHECK (
                        event IN ('requested', 'approved', 'rejected', 'cancelled', 'completed')
                    ),
                    actor TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ticket_events_ticket ON ticket_events(ticket_id, id);

                -- One row per person told about an event; read_at is empty until they open it.
                CREATE TABLE IF NOT EXISTS notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    recipient TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL DEFAULT '',
                    ticket_id INTEGER REFERENCES retention_tickets(id) ON DELETE CASCADE,
                    customer_id TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    read_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_notifications_recipient
                    ON notifications(recipient, read_at, id);

                -- Messages for the chat webhook, with the outcome of each attempt.
                CREATE TABLE IF NOT EXISTS notification_deliveries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticket_id INTEGER REFERENCES retention_tickets(id) ON DELETE CASCADE,
                    event TEXT NOT NULL,
                    message TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued'
                        CHECK (status IN ('queued', 'sending', 'sent', 'failed')),
                    error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    finished_at TEXT
                );
                """
            )
            self._migrate_feature_tables(connection)
            self._migrate_tickets(connection)

    @staticmethod
    def _migrate_tickets(connection: sqlite3.Connection) -> None:
        """Add the approval columns to a ticket table created before approvals had states."""
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(retention_tickets)")}
        for name, definition in (
            ("requested_by", "TEXT NOT NULL DEFAULT ''"),
            ("decided_by", "TEXT"),
            ("decided_at", "TEXT"),
            ("decision_note", "TEXT NOT NULL DEFAULT ''"),
            ("completed_by", "TEXT"),
            ("completed_at", "TEXT"),
            ("completion_note", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in columns:
                connection.execute(f"ALTER TABLE retention_tickets ADD COLUMN {name} {definition}")
        try:
            connection.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_one_waiting_ticket_per_customer
                    ON retention_tickets(customer_id) WHERE status = 'pending_approval'
                """
            )
        except sqlite3.IntegrityError:
            # Tickets from before this rule can already break it. They are left as they are;
            # the service still refuses new duplicates, and the index appears once they are decided.
            pass

    @staticmethod
    def _migrate_feature_tables(connection: sqlite3.Connection) -> None:
        """Add columns that newer code expects to feature tables built by an older ETL run."""
        for table in ("customer_current_features", "customer_history_features"):
            columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
            if columns and "customer_name" not in columns:
                connection.execute(
                    f"ALTER TABLE {table} ADD COLUMN customer_name TEXT NOT NULL DEFAULT ''"
                )

    def reset_operational_tables(self) -> None:
        """Clear generated runtime state while preserving schemas and feature data."""
        with self.connect() as connection:
            for table in [
                "notification_deliveries",
                "notifications",
                "ticket_events",
                "session_messages",
                "customer_memories",
                "predictions",
                "retention_tickets",
                "feedback",
                # Records attached to customers go with the customer table, which the ETL
                # run that follows a reset rebuilds. User accounts are kept.
                "follow_ups",
                "contacts",
                "customer_changes",
                "import_batches",
            ]:
                connection.execute(f"DELETE FROM {table}")

