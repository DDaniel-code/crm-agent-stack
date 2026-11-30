"""Run the ETL pipeline. Synthetic raw data is generated first when it is missing."""

from __future__ import annotations

import argparse
import json

from app.core.config import get_settings
from app.repositories.database import Database
from pipelines.etl.pipeline import run_etl
from pipelines.etl.synthetic import generate_customer_datasets


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=1200, help="historical rows to generate")
    parser.add_argument(
        "--regenerate", action="store_true", help="overwrite existing synthetic raw files"
    )
    args = parser.parse_args()

    settings = get_settings()
    history_path = settings.raw_history_data_path
    current_path = settings.raw_current_data_path
    if args.regenerate or not (history_path.exists() and current_path.exists()):
        generate_customer_datasets(
            history_path,
            current_path,
            history_rows=args.rows,
            current_rows=max(150, args.rows // 4),
        )
    report = run_etl(
        history_path,
        current_path,
        Database(settings.database_path),
        report_path=settings.database_path.parent / "etl_report.json",
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
