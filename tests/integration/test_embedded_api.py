"""The console's built-in API: one process serves the whole demo."""

import httpx
import pytest

from app.ui.embedded_api import ensure_running


@pytest.mark.slow
def test_built_in_api_starts_once_and_serves_data():
    url = ensure_running()
    assert ensure_running() == url

    health = httpx.get(f"{url}/health", timeout=10.0)
    assert health.status_code == 200

    customers = httpx.get(f"{url}/v1/customers/high-risk", params={"limit": 3}, timeout=30.0)
    assert customers.status_code == 200
    assert customers.json()

    evaluation = httpx.get(f"{url}/v1/operations/evaluation", timeout=30.0).json()
    assert evaluation["agent_evaluation"]["metrics"]["case_count"] > 0
