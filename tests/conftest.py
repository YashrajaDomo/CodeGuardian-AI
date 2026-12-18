"""Test configuration: fully local mode in an isolated temporary data/work directory."""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="cg-tests-"))
os.environ.update({
    "USE_MOCKS": "true", "GITHUB_MOCK": "true", "DATA_DIR": str(_TMP / "data"), "WORK_DIR": str(_TMP / "work"),
    "LOCAL_LLM_BASE_URL": "", "API_KEY": "test-key", "REPO_MCP_URL": "", "ANALYSIS_MCP_URL": "",
    "GITHUB_MCP_URL": "", "REPORT_MCP_URL": "", "INTERNAL_TOKEN": "", "USE_RAG": "true", "PROMPT_VERSION": "v2",
    "SCANNER_A2A_URL": "", "VALIDATOR_A2A_URL": "", "REPORT_A2A_URL": "", "REPORT_VALIDATOR_A2A_URL": "",
    "PRGATE_A2A_URL": "", "WEBHOOK_SECRET": "test-webhook-secret", "FOUNDRY_PROJECT_ENDPOINT": "",
    "FOUNDRY_AGENT_ID": "", "PR_REVIEWERS": "",
})

ROOT = Path(__file__).resolve().parent.parent

# One in-memory tracer provider for the whole session, set before any service calls telemetry.configure() (which then
# keeps it instead of installing its own): tests can read every finished span.
from opentelemetry import trace  # noqa: E402
from opentelemetry.sdk.trace import TracerProvider  # noqa: E402
from opentelemetry.sdk.trace.export import SimpleSpanProcessor  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter  # noqa: E402

SPANS = InMemorySpanExporter()
_tp = TracerProvider()
_tp.add_span_processor(SimpleSpanProcessor(SPANS))
trace.set_tracer_provider(_tp)


def reset_caches() -> None:
    from common import embeddings, memory, storage
    from common.config import reset_settings
    from common.llm import reset_chat_model
    from mcp_servers.github_mcp.backend import reset_backend
    from rag import store

    if memory.get_memory.cache_info().currsize:  # close SQLite handle (Windows file locks)
        backend = memory.get_memory().b
        if hasattr(backend, "conn"):
            backend.conn.close()
    reset_settings()
    reset_chat_model()
    reset_backend()
    memory.get_memory.cache_clear()
    storage.get_storage.cache_clear()
    store.get_store.cache_clear()
    embeddings.get_embeddings.cache_clear()


@pytest.fixture(autouse=True)
def _fresh_caches():
    reset_caches()
    yield


@pytest.fixture()
def fresh_memory():
    """Isolated SQLite memory for one test."""
    from common.config import get_settings

    db = get_settings().sqlite_path
    if db.exists():
        db.unlink()
    reset_caches()
    yield
    reset_caches()


@pytest.fixture(scope="session")
def seeded_repo_id() -> str:
    from mcp_servers.repo_mcp.tools import clone_repo

    return clone_repo("local:seeded_repo")["repo"]


@pytest.fixture(scope="session", autouse=True)
def _cleanup():
    yield
    shutil.rmtree(_TMP, ignore_errors=True)
