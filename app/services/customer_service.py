"""Creating, editing and importing customer records.

Every write goes through the same rules as the ETL pipeline (validate, then compute the
derived features) and leaves a row in the change history: who, when, old and new values.
An import is all-or-nothing, and the uploaded file is kept with the batch.
"""

from __future__ import annotations

import hashlib
import io
from datetime import date

import pandas as pd
from pydantic import ValidationError

from app.core.exceptions import ConflictError, CustomerNotFoundError, DataValidationError
from app.models.crm import (
    CustomerChange,
    CustomerCreate,
    CustomerInput,
    ImportBatch,
    ImportRequest,
    ImportResult,
    User,
)
from app.repositories.crm_repository import CrmRepository
from app.repositories.customer_repository import CustomerRepository
from app.repositories.database import Database
from pipelines.etl.transform import transform_customer_data
from pipelines.etl.validate import validate_raw_data

ENTERED_FIELDS = list(CustomerInput.model_fields)
REQUIRED_IMPORT_COLUMNS = ["customer_id"] + [
    name for name in ENTERED_FIELDS if name not in {"customer_name", "customer_notes"}
]
INTEGER_FIELDS = {
    name for name, field in CustomerInput.model_fields.items() if field.annotation is int
}
MAX_IMPORT_ROWS = 5_000
MAX_REPORTED_ERRORS = 20


def import_template() -> str:
    """A header row plus one example, as a starting point for an import file."""
    example = {
        "customer_id": "CUST-9001",
        "customer_name": "Example Trading",
        "segment": "SMB",
        "region": "EMEA",
        "customer_notes": "",
        "licensed_seats": 40,
        "active_seat_ratio_30d": 0.6,
        "champion_count": 1,
        "tenure_months": 14,
        "monthly_revenue": 1200,
        "logins_30d": 25,
        "usage_change_pct": -5,
        "support_tickets_90d": 2,
        "nps": 20,
        "days_to_renewal": 90,
        "payment_failures_90d": 0,
        "onboarding_complete": 1,
    }
    return pd.DataFrame([example]).to_csv(index=False)


def _plain(value):
    """A JSON- and SQLite-friendly copy of a pandas or numpy scalar."""
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    if hasattr(value, "item"):
        return value.item()
    return value


class CustomerService:
    def __init__(self, database: Database, customers: CustomerRepository, crm: CrmRepository):
        self.database = database
        self.customers = customers
        self.crm = crm

    # ------------------------------------------------------------- helpers

    @staticmethod
    def _feature_row(customer_id: str, data: CustomerInput, snapshot: str | None = None) -> dict:
        entered = data.model_dump()
        entered["onboarding_complete"] = int(entered["onboarding_complete"])
        frame = pd.DataFrame(
            [{"customer_id": customer_id, **entered, "snapshot_date": snapshot or date.today().isoformat()}]
        )
        validate_raw_data(frame, requires_label=False)
        row = transform_customer_data(frame).iloc[0].to_dict()
        return {name: _plain(value) for name, value in row.items()}

    @staticmethod
    def _diff(existing: dict | None, new_row: dict) -> dict[str, list]:
        changes: dict[str, list] = {}
        for name in ENTERED_FIELDS:
            old = existing.get(name) if existing else None
            new = new_row[name]
            if existing is not None and name == "customer_name" and old is None:
                old = ""
            same = old == new or (
                isinstance(old, (int, float))
                and isinstance(new, (int, float))
                and abs(float(old) - float(new)) < 1e-9
            )
            if existing is None or not same:
                changes[name] = [old, new]
        return changes

    # ---------------------------------------------------------- form entry

    def create(self, request: CustomerCreate, user: User) -> str:
        customer_id = request.customer_id or self.customers.next_customer_id()
        if self.customers.exists(customer_id):
            raise ConflictError(f"Customer {customer_id!r} already exists")
        data = CustomerInput.model_validate(request.model_dump(exclude={"customer_id"}))
        row = self._feature_row(customer_id, data)
        with self.database.connect() as connection:
            self.customers.write(connection, row)
            self.crm.add_change(
                connection,
                customer_id=customer_id,
                action="created",
                source="form",
                changes=self._diff(None, row),
                changed_by=user.username,
            )
        return customer_id

    def update(self, customer_id: str, data: CustomerInput, user: User) -> dict[str, list]:
        """Apply an edit and return what changed (empty when nothing did)."""
        existing = self.customers.get_row(customer_id)
        if existing is None:
            raise CustomerNotFoundError(f"Customer {customer_id!r} was not found")
        row = self._feature_row(customer_id, data)
        changes = self._diff(existing, row)
        if not changes:
            return {}
        with self.database.connect() as connection:
            self.customers.write(connection, row)
            self.crm.add_change(
                connection,
                customer_id=customer_id,
                action="updated",
                source="form",
                changes=changes,
                changed_by=user.username,
            )
        return changes

    def history(self, customer_id: str) -> list[CustomerChange]:
        if not self.customers.exists(customer_id):
            raise CustomerNotFoundError(f"Customer {customer_id!r} was not found")
        return self.crm.list_changes(customer_id)

    # -------------------------------------------------------------- import

    @staticmethod
    def _parse(content: str) -> pd.DataFrame:
        try:
            frame = pd.read_csv(io.StringIO(content), dtype=str, keep_default_na=False)
        except Exception as exc:  # pandas raises several unrelated types for a bad file
            raise DataValidationError(f"The file could not be read as CSV: {exc}") from exc
        frame.columns = [str(column).strip() for column in frame.columns]
        missing = [name for name in REQUIRED_IMPORT_COLUMNS if name not in frame.columns]
        if missing:
            raise DataValidationError(f"Missing required columns: {missing}")
        if frame.empty:
            raise DataValidationError("The file has no data rows")
        if len(frame) > MAX_IMPORT_ROWS:
            raise DataValidationError(f"The file has more than {MAX_IMPORT_ROWS} rows")
        return frame

    @staticmethod
    def _row_to_request(raw: dict[str, str]) -> CustomerCreate:
        payload: dict[str, object] = {}
        for name in ["customer_id", *ENTERED_FIELDS]:
            if name not in raw:
                continue
            value = raw[name].strip()
            if name in INTEGER_FIELDS and value:
                try:
                    number = float(value)
                    if number.is_integer():
                        value = str(int(number))
                except ValueError:
                    pass
            payload[name] = value
        return CustomerCreate.model_validate(payload)

    def import_csv(self, request: ImportRequest, user: User) -> ImportResult:
        frame = self._parse(request.content)
        has_snapshot = "snapshot_date" in frame.columns
        errors: list[str] = []
        prepared: list[tuple[str, dict]] = []
        seen: set[str] = set()
        for position, raw in enumerate(frame.to_dict(orient="records"), start=2):
            label = f"line {position}"
            try:
                parsed = self._row_to_request(raw)
                if parsed.customer_id is None:
                    raise ValueError("customer_id is empty")
                if parsed.customer_id in seen:
                    raise ValueError(f"customer_id {parsed.customer_id} appears more than once")
                seen.add(parsed.customer_id)
                snapshot = None
                if has_snapshot and raw["snapshot_date"].strip():
                    snapshot = date.fromisoformat(raw["snapshot_date"].strip()).isoformat()
                data = CustomerInput.model_validate(parsed.model_dump(exclude={"customer_id"}))
                prepared.append(
                    (parsed.customer_id, self._feature_row(parsed.customer_id, data, snapshot))
                )
            except ValidationError as exc:
                for problem in exc.errors():
                    field = ".".join(str(part) for part in problem["loc"]) or "row"
                    errors.append(f"{label}: {field}: {problem['msg']}")
            except (ValueError, DataValidationError) as exc:
                errors.append(f"{label}: {exc}")
        if errors:
            shown = errors[:MAX_REPORTED_ERRORS]
            more = len(errors) - len(shown)
            suffix = f" (and {more} more)" if more > 0 else ""
            raise DataValidationError(
                "Nothing was imported. Fix these and upload again: " + "; ".join(shown) + suffix
            )

        created: list[str] = []
        updated: list[str] = []
        unchanged: list[str] = []
        with self.database.connect() as connection:
            planned: list[tuple[str, dict, str, dict[str, list]]] = []
            for customer_id, row in prepared:
                existing = self.customers.get_row(customer_id, connection)
                changes = self._diff(existing, row)
                if existing is None:
                    created.append(customer_id)
                    planned.append((customer_id, row, "created", changes))
                elif changes:
                    updated.append(customer_id)
                    planned.append((customer_id, row, "updated", changes))
                else:
                    unchanged.append(customer_id)
            batch_id: int | None = None
            if not request.dry_run:
                batch_id = self.crm.add_import_batch(
                    connection,
                    filename=request.filename,
                    content_sha256=hashlib.sha256(request.content.encode("utf-8")).hexdigest(),
                    raw_content=request.content,
                    row_count=len(prepared),
                    created_count=len(created),
                    updated_count=len(updated),
                    unchanged_count=len(unchanged),
                    imported_by=user.username,
                )
                for customer_id, row, action, changes in planned:
                    self.customers.write(connection, row)
                    self.crm.add_change(
                        connection,
                        customer_id=customer_id,
                        action=action,
                        source="import",
                        changes=changes,
                        changed_by=user.username,
                        import_batch_id=batch_id,
                    )
        return ImportResult(
            dry_run=request.dry_run,
            filename=request.filename,
            row_count=len(prepared),
            created=created,
            updated=updated,
            unchanged=unchanged,
            import_batch_id=batch_id,
        )

    def import_batches(self) -> list[ImportBatch]:
        return self.crm.list_import_batches()
