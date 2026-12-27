"""Shared fixtures: an API client on a private copy of the database, already signed in."""

from __future__ import annotations

import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import container_dependency
from app.api.main import app
from app.core.config import get_settings
from app.core.container import ApplicationContainer
from app.models.crm import UserCreate

TEST_PASSWORD = "correct-horse-battery"


def sign_in(client: TestClient, username: str, password: str = TEST_PASSWORD) -> dict[str, str]:
    response = client.post("/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture
def api(tmp_path: Path):
    """Build a client. `api()` is signed in as an editor; `api(role=None)` is signed out."""

    def build(
        role: str | None = "editor", *, keep_database: bool = False, **overrides
    ) -> TestClient:
        """`keep_database=True` reopens the database of an earlier client instead of a fresh copy."""
        settings = get_settings()
        database_path = tmp_path / "crm.db"
        model_path = tmp_path / "churn_model.joblib"
        metadata_path = tmp_path / "churn_model_metadata.json"
        if not (keep_database and database_path.exists()):
            shutil.copy2(settings.database_path, database_path)
        shutil.copy2(settings.model_path, model_path)
        if settings.model_metadata_path.exists():
            shutil.copy2(settings.model_metadata_path, metadata_path)
        test_settings = replace(
            settings,
            database_path=database_path,
            model_path=model_path,
            model_metadata_path=metadata_path,
            retrieval_backend="lexical",
            retrieval_chroma_persist_path=tmp_path / "chroma",
            **{
                # The strict defaults, whatever the local configuration file says.
                "auth_demo_account": False,
                "admin_username": "",
                "admin_password": "",
                "approval_approver_role": "admin",
                "approval_allow_self": False,
                "notify_webhook_url": "",
                "notify_webhook_format": "text",
                **overrides,
            },
        )
        container = ApplicationContainer(test_settings)
        for name, user_role in (("ada", "admin"), ("eve", "editor"), ("vic", "viewer")):
            if container.user_repository.get(name) is None:
                container.auth_service.create_user(
                    UserCreate(
                        username=name,
                        display_name=name.title(),
                        role=user_role,
                        password=TEST_PASSWORD,
                    )
                )
        app.dependency_overrides[container_dependency] = lambda: container
        client = TestClient(app)
        client.container = container  # type: ignore[attr-defined]
        if role is not None:
            username = {"admin": "ada", "editor": "eve", "viewer": "vic"}[role]
            client.headers.update(sign_in(client, username))
        return client

    yield build
    app.dependency_overrides.clear()
