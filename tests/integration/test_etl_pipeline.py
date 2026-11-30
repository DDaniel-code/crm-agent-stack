from pathlib import Path

import pytest

from app.core.exceptions import CustomerNotFoundError
from app.repositories.customer_repository import CustomerRepository
from app.repositories.database import Database
from pipelines.etl.pipeline import run_etl
from pipelines.etl.synthetic import generate_customer_datasets


@pytest.fixture
def loaded_database(tmp_path: Path) -> Database:
    history_path = tmp_path / "raw" / "history.csv"
    current_path = tmp_path / "raw" / "current.csv"
    generate_customer_datasets(history_path, current_path, history_rows=200, current_rows=50)
    database = Database(tmp_path / "test.db")
    report = run_etl(history_path, current_path, database, report_path=tmp_path / "report.json")
    assert report["status"] == "success"
    assert report["history_loaded_rows"] == 200
    assert report["current_loaded_rows"] == 50
    assert (tmp_path / "report.json").exists()
    return database


def test_repository_reads_loaded_customers(loaded_database: Database) -> None:
    repository = CustomerRepository(loaded_database)
    customer_ids = repository.list_ids(limit=1000)
    assert len(customer_ids) == 50
    profile = repository.get(customer_ids[0])
    assert profile.customer_id == customer_ids[0]
    assert profile.churned is None
    assert 0 <= profile.engagement_score <= 1


def test_segment_benchmark_uses_history(loaded_database: Database) -> None:
    repository = CustomerRepository(loaded_database)
    profile = repository.get(repository.list_ids(limit=1)[0])
    benchmark = repository.segment_benchmark(profile.segment)
    assert benchmark["customer_count"] > 0
    assert 0 <= benchmark["observed_churn_rate"] <= 1


def test_unknown_customer_raises(loaded_database: Database) -> None:
    with pytest.raises(CustomerNotFoundError):
        CustomerRepository(loaded_database).get("CUST-9999")


def test_rerun_is_idempotent(loaded_database: Database, tmp_path: Path) -> None:
    run_etl(tmp_path / "raw" / "history.csv", tmp_path / "raw" / "current.csv", loaded_database)
    assert len(CustomerRepository(loaded_database).list_ids(limit=1000)) == 50
