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

    assert httpx.get(f"{url}/v1/customers/high-risk", timeout=10.0).status_code == 401
    session = httpx.post(f"{url}/v1/auth/demo", timeout=10.0)
    assert session.status_code == 200, "the local configuration ships with the demo account on"
    headers = {"Authorization": f"Bearer {session.json()['token']}"}

    customers = httpx.get(
        f"{url}/v1/customers/high-risk", params={"limit": 3}, headers=headers, timeout=30.0
    )
    assert customers.status_code == 200
    assert customers.json()

    evaluation = httpx.get(f"{url}/v1/operations/evaluation", headers=headers, timeout=30.0).json()
    assert evaluation["agent_evaluation"]["metrics"]["case_count"] > 0


RESTART_SCRIPT = """
import time
import httpx
from app.ui.embedded_api import code_version, ensure_running

assert code_version() == code_version()
first = ensure_running("one")
assert ensure_running("one") == first
import app.api.main as before

second = ensure_running("two")
assert second != first
import app.api.main as after

assert after is not before, "the application modules were not re-imported"
assert httpx.get(second + "/health", timeout=10).status_code == 200
assert httpx.get(second + "/v1/auth/config", timeout=10).status_code == 200
for _ in range(50):
    try:
        httpx.get(first + "/health", timeout=1)
    except httpx.HTTPError:
        break
    time.sleep(0.2)
else:
    raise AssertionError("the earlier API is still answering")
print("restarted")
"""


@pytest.mark.slow
def test_built_in_api_restarts_when_the_code_version_changes():
    """Run in a child process: the restart re-imports the application modules."""
    import subprocess
    import sys

    from app.core.config import PROJECT_ROOT

    result = subprocess.run(
        [sys.executable, "-c", RESTART_SCRIPT],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    assert "restarted" in result.stdout
