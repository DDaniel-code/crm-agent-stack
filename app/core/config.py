from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def _absolute(path_value: str) -> Path:
    path = Path(path_value)
    return path if path.is_absolute() else PROJECT_ROOT / path


@dataclass(frozen=True)
class Settings:
    app_name: str
    environment: str
    database_path: Path
    raw_history_data_path: Path
    raw_current_data_path: Path
    log_level: str

    def ensure_directories(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.raw_history_data_path.parent.mkdir(parents=True, exist_ok=True)
        self.raw_current_data_path.parent.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Resolve settings: environment variables override configs/<env>.yaml, which overrides base."""
    load_dotenv(PROJECT_ROOT / ".env")
    environment = os.getenv("APP_ENV", "local")
    config = _deep_merge(
        _load_yaml(PROJECT_ROOT / "configs/base.yaml"),
        _load_yaml(PROJECT_ROOT / f"configs/{environment}.yaml"),
    )
    storage = config.get("storage", {})
    application = config.get("application", {})

    settings = Settings(
        app_name=os.getenv("APP_NAME", application.get("name", "CRM Agent Stack")),
        environment=environment,
        database_path=_absolute(
            os.getenv("DATABASE_PATH", storage.get("database_path", "artifacts/crm.db"))
        ),
        raw_history_data_path=_absolute(
            os.getenv(
                "RAW_HISTORY_DATA_PATH",
                storage.get("raw_history_data_path", "data/raw/customer_history.csv"),
            )
        ),
        raw_current_data_path=_absolute(
            os.getenv(
                "RAW_CURRENT_DATA_PATH",
                storage.get("raw_current_data_path", "data/raw/current_customers.csv"),
            )
        ),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
    )
    settings.ensure_directories()
    return settings
