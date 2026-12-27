"""Run the API inside the console's own process.

Used when API_URL is not set: one `streamlit run` then gives a complete demo. The first
start prepares demo data and trains the model when they are missing.

Hosts that update the source of a running app (Streamlit Community Cloud does this on
every push) re-run the console script but keep the process, so the API started earlier
would keep serving the old code. `ensure_running` therefore takes a version of the code
and starts a fresh API when it changes.
"""

from __future__ import annotations

import asyncio
import hashlib
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import uvicorn

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_CODE_FOLDERS = ("app", "pipelines", "scripts", "configs")
_RELOADED_PACKAGES = {"app", "pipelines", "scripts"}

# Kept on `sys` so the running server is still known if this module itself is re-imported.
_STATE: dict = sys.__dict__.setdefault(
    "_crm_agent_stack_embedded_api",
    {"lock": threading.Lock(), "url": None, "version": None, "server": None},
)


def code_version() -> str:
    """A fingerprint of the source and configuration files as they are on disk now."""
    digest = hashlib.sha256()
    for folder in _CODE_FOLDERS:
        for path in sorted((PROJECT_ROOT / folder).rglob("*")):
            if path.suffix in {".py", ".yaml"} and path.is_file():
                stat = path.stat()
                digest.update(f"{path.relative_to(PROJECT_ROOT)}:{stat.st_size}:{stat.st_mtime_ns}\n".encode())
    return digest.hexdigest()[:16]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _forget_application_modules() -> None:
    """Drop imported application modules so the next import reads the files again."""
    for name in list(sys.modules):
        package = name.split(".")[0]
        if package in _RELOADED_PACKAGES and name != package and not name.startswith("app.ui"):
            del sys.modules[name]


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


def ensure_running(version: str = "", startup_timeout_seconds: float = 60.0) -> str:
    """Return the base URL of the built-in API, starting or restarting it when needed.

    The API is started once per process and per `version`. A call with a different
    version stops the running API and starts one from the code now on disk.
    """
    with _STATE["lock"]:
        if _STATE["url"] is not None and _STATE["version"] == version:
            return _STATE["url"]
        restarting = _STATE["server"] is not None
        if restarting:
            _STATE["server"].should_exit = True
            _STATE.update(url=None, server=None)
        if restarting or version:
            # A versioned start always reads the code from disk, including the case where
            # an earlier copy of this module started an API this state does not know about.
            _forget_application_modules()
        _prepare_demo_data()
        port = _free_port()
        server = uvicorn.Server(
            uvicorn.Config("app.api.main:app", host="127.0.0.1", port=port, log_level="warning")
        )
        threading.Thread(target=server.run, name=f"embedded-api-{port}", daemon=True).start()
        url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + startup_timeout_seconds
        while time.monotonic() < deadline:
            try:
                if httpx.get(f"{url}/health", timeout=2.0).status_code == 200:
                    _STATE.update(url=url, version=version, server=server)
                    return url
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        server.should_exit = True
        raise RuntimeError(f"The built-in API did not start within {startup_timeout_seconds:.0f}s")
