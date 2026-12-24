"""Skip the tests that need the optional `llm` extra when it is not installed."""

import importlib.util

LLM_EXTRA_TESTS = [
    "test_agent_skills.py",
    "test_llm_provider.py",
    "test_ollama_provider_behavior.py",
]
LLM_EXTRA_INSTALLED = importlib.util.find_spec("agent_framework") is not None

collect_ignore = [] if LLM_EXTRA_INSTALLED else list(LLM_EXTRA_TESTS)


def pytest_report_header() -> str:
    if LLM_EXTRA_INSTALLED:
        return "llm extra: installed, provider tests included"
    return f"llm extra: not installed, skipping {', '.join(LLM_EXTRA_TESTS)}"
