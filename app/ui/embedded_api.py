"""Run the API inside the console's own process.

Used when API_URL is not set: one `streamlit run` then gives a complete demo. The first
start prepares demo data and trains the model when they are missing.
"""

from __future__ import annotations

import asyncio
import socket
import threading
import time

import httpx
import uvicorn

_lock = threading.Lock()
_url: str | None = None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _prepare_demo_data() -> None:
    from scripts.bootstrap import bootstrap, demo_data_ready

    if not demo_data_ready():
        bootstrap()
    _prepare_evaluation_report()


def _prepare_evaluation_report() -> None:
    """Score the golden cases once so the Agent Evaluation page has results to show."""
    from app.core.container import get_container
    from pipelines.evaluation.run_agent_eval import evaluate_agent

    container = get_container()
    report_path = container.settings.database_path.parent / "evaluations" / "agent_eval.json"
    golden_path = container.settings.golden_dataset_path
    if report_path.exists() or not golden_path.exists():
        return

    def run() -> None:
        asyncio.run(evaluate_agent(container.workflow, golden_path, report_path))

    # A separate thread gives the coroutine its own event loop whatever the caller is running.
    worker = threading.Thread(target=run, name="demo-evaluation")
    worker.start()
    worker.join()


def ensure_running(startup_timeout_seconds: float = 60.0) -> str:
    """Start the API once per process and return its base URL."""
    global _url
    with _lock:
        if _url is not None:
            return _url
        _prepare_demo_data()
        port = _free_port()
        server = uvicorn.Server(
            uvicorn.Config("app.api.main:app", host="127.0.0.1", port=port, log_level="warning")
        )
        threading.Thread(target=server.run, name="embedded-api", daemon=True).start()
        url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + startup_timeout_seconds
        while time.monotonic() < deadline:
            try:
                if httpx.get(f"{url}/health", timeout=2.0).status_code == 200:
                    _url = url
                    return url
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        raise RuntimeError(f"The built-in API did not start within {startup_timeout_seconds:.0f}s")
