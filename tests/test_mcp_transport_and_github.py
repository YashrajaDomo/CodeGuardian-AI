"""MCP servers over the real streamable-HTTP transport + github-mcp mock backend."""
import socket
import threading
import time

import httpx
import pytest
import uvicorn

from common.config import reset_settings
from common.mcp_client import MCPToolbox
from mcp_servers.github_mcp import tools as gh


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def repo_mcp_server(monkeypatch):
    port = _free_port()
    monkeypatch.setenv("INTERNAL_TOKEN", "s3cret-internal")
    reset_settings()
    from mcp_servers.common_server import BearerAuth
    from mcp_servers.repo_mcp.server import mcp

    app = mcp.streamable_http_app()
    app.add_middleware(BearerAuth, token="s3cret-internal")
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    th.join(timeout=5)


async def test_repo_mcp_over_streamable_http(repo_mcp_server, seeded_repo_id, monkeypatch):
    assert httpx.post(repo_mcp_server, json={}).status_code == 401  # bearer required
    monkeypatch.setenv("REPO_MCP_URL", repo_mcp_server)
    reset_settings()
    tb = MCPToolbox()
    assert tb.mode("repo") == "http"
    names = {t.name for t in await tb.langchain_tools("repo")}
    assert {"clone_repo", "list_files", "read_file", "search_code", "get_file_hash"} <= names
    files = await tb.call("repo", "list_files", repo=seeded_repo_id)
    assert "app/db/users.py" in files["files"]
    chunk = await tb.call("repo", "read_file", repo=seeded_repo_id, path="app/db/users.py", start=13, end=14)
    assert chunk["start"] == 13 and "cursor.execute(query)" in chunk["content"]
    bad = await tb.call("repo", "read_file", repo=seeded_repo_id, path="../../x", start=1, end=2)
    assert "error" in bad


def test_github_mock_flow():
    pr = gh.get_pr("demo", "shop", 1)
    assert pr["head_sha"].startswith("1111") and pr["clone_url"] == "local:pr_fixtures/1/head"
    assert gh.get_pr_files("demo", "shop", 1)["files"][0]["filename"] == "app/db/orders_repo.py"
    assert "+    cursor.execute" in gh.get_pr_diff("demo", "shop", 1)["diff"]
    run = gh.create_check_run("demo", "shop", pr["head_sha"])
    gh.update_check_run("demo", "shop", run["id"], "completed", "failure", summary="blocked",
                        annotations=[{"path": "app/db/orders_repo.py", "start_line": 6, "end_line": 6,
                                      "annotation_level": "failure", "message": "SQL injection"}])
    gh.submit_review("demo", "shop", 1, "REQUEST_CHANGES", "Blocked by CodeGuardian AI")
    from mcp_servers.github_mcp.backend import backend

    kinds = [e["kind"] for e in backend().events("demo", "shop")]
    assert kinds[-3:] == ["check_run", "check_run_update", "review"]
    with pytest.raises(ValueError):
        gh.submit_review("demo", "shop", 1, "MERGE", "x")
    with pytest.raises(ValueError):
        gh.get_pr("../etc", "shop", 1)
