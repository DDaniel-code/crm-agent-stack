from __future__ import annotations

import re
import sqlite3

from app.core.exceptions import CustomerNotFoundError
from app.models.domain import CustomerProfile
from app.repositories.database import Database


class CustomerRepository:
    def __init__(self, database: Database):
        self.database = database

    def get(self, customer_id: str) -> CustomerProfile:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM customer_current_features WHERE customer_id = ?", (customer_id,)
            ).fetchone()
        if row is None:
            raise CustomerNotFoundError(f"Customer {customer_id!r} was not found")
        payload = dict(row)
        payload.setdefault("customer_notes", "")
        payload["onboarding_complete"] = bool(payload["onboarding_complete"])
        return CustomerProfile.model_validate(payload)

    def list_ids(self, limit: int = 100) -> list[str]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT customer_id FROM customer_current_features ORDER BY customer_id LIMIT ?", (limit,)
            ).fetchall()
        return [str(row["customer_id"]) for row in rows]

    def segment_benchmark(self, segment: str) -> dict[str, float | int | str]:
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT
                    segment,
                    COUNT(*) AS customer_count,
                    AVG(logins_30d) AS avg_logins_30d,
                    AVG(active_seat_ratio_30d) AS avg_active_seat_ratio_30d,
                    AVG(champion_count) AS avg_champion_count,
                    AVG(usage_change_pct) AS avg_usage_change_pct,
                    AVG(support_tickets_90d) AS avg_support_tickets_90d,
                    AVG(nps) AS avg_nps,
                    AVG(churned) AS observed_churn_rate
                FROM customer_history_features
                WHERE segment = ?
                GROUP BY segment
                """,
                (segment,),
            ).fetchone()
        return dict(row) if row else {"segment": segment, "customer_count": 0}

    # ------------------------------------------------------------ records

    def exists(self, customer_id: str) -> bool:
        return self.get_row(customer_id) is not None

    def get_row(
        self, customer_id: str, connection: sqlite3.Connection | None = None
    ) -> dict | None:
        """The stored row as it is, including columns CustomerProfile does not carry."""
        query = "SELECT * FROM customer_current_features WHERE customer_id = ?"
        if connection is not None:
            row = connection.execute(query, (customer_id,)).fetchone()
        else:
            with self.database.connect() as own:
                row = own.execute(query, (customer_id,)).fetchone()
        return dict(row) if row else None

    def search(self, query: str = "", limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
        pattern = f"%{query.strip().lower()}%"
        where = "LOWER(customer_id) LIKE ? OR LOWER(customer_name) LIKE ?"
        with self.database.connect() as connection:
            total = connection.execute(
                f"SELECT COUNT(*) AS n FROM customer_current_features WHERE {where}",
                (pattern, pattern),
            ).fetchone()["n"]
            rows = connection.execute(
                f"""
                SELECT customer_id, customer_name, segment, region, monthly_revenue,
                       licensed_seats, days_to_renewal, snapshot_date
                FROM customer_current_features
                WHERE {where}
                ORDER BY customer_id LIMIT ? OFFSET ?
                """,
                (pattern, pattern, limit, offset),
            ).fetchall()
        return [dict(row) for row in rows], int(total)

    def regions(self) -> list[str]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT DISTINCT region FROM customer_current_features ORDER BY region"
            ).fetchall()
        return [str(row["region"]) for row in rows]

    def next_customer_id(self) -> str:
        """The next free CUST-NNNN id."""
        highest = 0
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT customer_id FROM customer_current_features WHERE customer_id LIKE 'CUST-%'"
            ).fetchall()
        for row in rows:
            match = re.fullmatch(r"CUST-(\d+)", str(row["customer_id"]))
            if match:
                highest = max(highest, int(match.group(1)))
        return f"CUST-{highest + 1:04d}"

    def write(self, connection: sqlite3.Connection, row: dict) -> None:
        """Insert or replace one customer row inside the caller's transaction."""
        columns = [
            info["name"] for info in connection.execute("PRAGMA table_info(customer_current_features)")
        ]
        unknown = set(row) - set(columns)
        if unknown:
            raise ValueError(f"Unknown customer columns: {sorted(unknown)}")
        names = list(row)
        placeholders = ", ".join("?" for _ in names)
        updates = ", ".join(f"{name} = excluded.{name}" for name in names if name != "customer_id")
        connection.execute(
            f"""
            INSERT INTO customer_current_features ({", ".join(names)}) VALUES ({placeholders})
            ON CONFLICT(customer_id) DO UPDATE SET {updates}
            """,
            [row[name] for name in names],
        )
