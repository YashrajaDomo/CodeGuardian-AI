"""Phase 8-10: LangGraph workflow (fan-out, retry loop, fail closed, interrupt/resume), PR gate policy and
GitHub results, A2A over real HTTP with auth and failure handling, and the signed GitHub webhook."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from langgraph.checkpoint.memory import InMemorySaver

from common.config import reset_settings
from common.models import Category, Finding, Severity
from services.orchestrator.events import bus
from services.orchestrator.runner import Orchestrator
from services.pr_gate_agent import policy


def _finding(sev: str, cat: str = "vulnerability", fid: str = "F1") -> Finding:
    return Finding(id=fid, category=Category(cat), severity=Severity(sev), title="t", file_path="a.py", start_line=3,
                   end_line=3, evidence="x = 1", explanation="e", suggested_fix="f", confidence=0.9, tools=["cg-rules"])


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ------------------------------------------------------------------ policy (section 4.4)
def test_gate_policy_table():
    assert policy.decide([_finding("critical")]).decision == "block"
    assert policy.decide([_finding("major", "bug")]).decision == "block"
    assert policy.decide([_finding("minor"), _finding("info", "code_smell", "F2")]).decision == "approve_with_warnings"
    assert policy.decide([]).decision == "approve"
    failed = policy.decide([], scan_status="failed", errors=["timeout"])
    assert failed.decision == "block" and failed.fail_closed and failed.conclusion == "failure"
    assert policy.decide([], report_status="defects").decision == "block"
    with pytest.raises(ValueError):
        policy.override({}, "lead", "short")
    assert policy.override({"blocking": ["F1"]}, "lead", "risk accepted by security lead").decision == "approve_override"


# ------------------------------------------------------------------ LangGraph workflow
async def test_full_scan_fans_out_and_publishes(fresh_memory):
    orch = Orchestrator(InMemorySaver())
    sid = await orch.start("local:seeded_repo", None, "full", {"groups": 3}, wait=True)
    st = await orch.state(sid)
    assert st["status"] == "completed", st.get("errors")
    events = bus.all(sid)
    scans = [e for e in events if e["type"] == "node_completed" and e["node"] == "scan"]
    assert len(scans) == len(st["groups"]) >= 2  # parallel file groups merged by the reducer
    order = [e["node"] for e in events if e["type"] == "node_completed" and e["node"] != "scan"]
    assert order == ["prepare_repo", "validate_findings", "build_report", "validate_report", "publish"]
    hops = {(e["agent"], e["skill"]) for e in events if e["type"] == "a2a"}
    assert {("scanner", "scan_files"), ("validator", "validate_findings"), ("report", "build_report"),
            ("report-validator", "validate_report")} <= hops
    assert all(e["scan_id"] == sid for e in events if e["type"] == "a2a")  # one correlation id across hops
    assert st["summary"]["total"] >= 20 and st["urls"]["html"]


async def test_broken_report_loops_then_fails_closed(fresh_memory):
    orch = Orchestrator(InMemorySaver())
    sid = await orch.start("local:seeded_repo", None, "full", {"break_report": True, "use_llm": False}, wait=True)
    st = await orch.state(sid)
    nodes = [e["node"] for e in bus.all(sid) if e["type"] == "node_completed"]
    assert nodes.count("build_report") == 3 and nodes[-1] == "fail"  # first build + 2 rebuilds, then fail
    assert st["status"] == "failed" and st["retry_count"] == 3


async def test_pr_block_interrupt_override_and_clean_pr(fresh_memory, monkeypatch):
    from common.memory import get_memory
    from mcp_servers.github_mcp.backend import backend
    from services.orchestrator import runner

    notifications = []

    async def capture_notification(run):
        notifications.append(run)

    monkeypatch.setattr(runner, "notify_scan", capture_notification)
    orch = Orchestrator(InMemorySaver())
    p1 = await orch.start("local:pr", None, "pr", {}, {"owner": "demo", "repo": "gate", "number": 1}, wait=True)
    st = await orch.state(p1)
    assert st["status"] == "awaiting_review" and st["next"] == ["human_review"]
    assert st["decision"]["decision"] == "block"
    assert notifications[-1]["status"] == "awaiting_review"
    assert notifications[-1]["trace_id"]
    posted = backend().events("demo", "gate")
    kinds = [e["kind"] for e in posted]
    assert "check_run" in kinds and "review" in kinds
    assert any(e["kind"] == "check_run_update" and e["conclusion"] == "failure" and e["annotations"] for e in posted)
    assert any(e["kind"] == "review" and e["event"] == "REQUEST_CHANGES" for e in posted)
    with pytest.raises(ValueError):  # not waiting any more after resume; a clean run cannot be resumed
        await orch.resume("scan-does-not-exist", {"action": "approve"})
    st = await orch.resume(p1, {"action": "approve", "user": "security-lead", "reason": "Hotfix, ticket SEC-42"})
    assert st["status"] == "overridden" and st["decision"]["decision"] == "approve_override"
    assert notifications[-1]["status"] == "overridden"
    assert get_memory().list_overrides("local:pr")[0]["reason"] == "Hotfix, ticket SEC-42"
    after = backend().events("demo", "gate")
    assert any(e["kind"] == "review" and e["event"] == "APPROVE" for e in after)
    assert any(e["kind"] == "check_run_update" and e["conclusion"] == "success" for e in after)

    p2 = await orch.start("local:pr", None, "pr", {}, {"owner": "demo", "repo": "gate", "number": 2}, wait=True)
    st2 = await orch.state(p2)
    assert st2["status"] == "completed" and st2["decision"]["decision"] == "approve"
    assert notifications[-1]["status"] == "completed"


async def test_agent_down_times_out_retries_once_and_fails_closed(fresh_memory, monkeypatch):
    monkeypatch.setenv("SCANNER_A2A_URL", f"http://127.0.0.1:{_port()}/")  # nothing listens there
    monkeypatch.setenv("A2A_TIMEOUT_SECONDS", "5")
    reset_settings()
    orch = Orchestrator(InMemorySaver())
    sid = await orch.start("local:seeded_repo", None, "full", {"groups": 1}, wait=True)
    st = await orch.state(sid)
    attempts = [e for e in bus.all(sid) if e["type"] == "a2a" and e["agent"] == "scanner"]
    assert [a["attempt"] for a in attempts] == [0, 1] and all(a["status"] == "failed" for a in attempts)
    assert st["status"] == "failed"


# ------------------------------------------------------------------ A2A over real HTTP
@pytest.fixture()
def pr_gate_server(monkeypatch):
    port = _port()
    monkeypatch.setenv("INTERNAL_TOKEN", "a2a-test-token")
    reset_settings()
    from common.a2a import create_a2a_app
    from services.pr_gate_agent.skills import SPEC

    server = uvicorn.Server(uvicorn.Config(create_a2a_app(SPEC, f"http://127.0.0.1:{port}/"), host="127.0.0.1",
                                           port=port, log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    for _ in range(200):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/"
    server.should_exit = True
    th.join(timeout=5)


async def test_a2a_card_auth_and_task(pr_gate_server, monkeypatch):
    from common.a2a import call_agent, fetch_card, trace_sink

    card = httpx.get(pr_gate_server + ".well-known/agent-card.json").json()
    assert card["name"] == "pr-gate-agent" and {s["id"] for s in card["skills"]} == {"decide_pr", "publish_result"}
    assert "bearer" in card["securitySchemes"]
    assert httpx.post(pr_gate_server, json={"jsonrpc": "2.0", "id": 1, "method": "SendMessage"}).status_code == 401
    monkeypatch.setenv("PRGATE_A2A_URL", pr_gate_server)
    reset_settings()
    hops: list[dict] = []
    trace_sink.set(hops.append)
    out = await call_agent("pr-gate", "decide_pr", {"findings": [_finding("critical").model_dump(mode="json")]},
                           scan_id="scan-a2a-test")
    assert out["decision"] == "block" and out["blocking"] == ["F1"]
    assert hops[0]["mode"] == "a2a" and hops[0]["scan_id"] == "scan-a2a-test" and hops[0]["status"] == "completed"
    assert (await fetch_card("pr-gate"))["mode"] == "a2a"


# ------------------------------------------------------------------ webhook
def _sign(body: bytes, secret: str = "test-webhook-secret") -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_github_webhook_signature_filtering_and_dedupe(fresh_memory):
    from fastapi.testclient import TestClient

    from services.orchestrator.main import app

    payload = {"action": "opened", "repository": {"full_name": "demo/hook", "clone_url": "local:pr"},
               "pull_request": {"number": 2, "title": "docs", "head": {"sha": "2" * 40, "ref": "docs"},
                                "base": {"ref": "main"}, "user": {"login": "dev"}, "html_url": "x"}}
    body = json.dumps(payload).encode()
    with TestClient(app) as client:
        h = {"X-GitHub-Event": "pull_request", "X-GitHub-Delivery": "d-1", "Content-Type": "application/json"}
        assert client.post("/webhooks/github", content=body, headers=h | {"X-Hub-Signature-256": "sha256=bad"}).status_code == 401
        assert client.post("/webhooks/github", content=body, headers=h).status_code == 401  # unsigned
        closed = json.dumps(payload | {"action": "closed"}).encode()
        r = client.post("/webhooks/github", content=closed, headers=h | {"X-Hub-Signature-256": _sign(closed)})
        assert r.json()["status"] == "ignored"
        r = client.post("/webhooks/github", content=body, headers=h | {"X-Hub-Signature-256": _sign(body)})
        assert r.status_code == 202 and r.json()["scan_id"].startswith("scan-")
        r2 = client.post("/webhooks/github", content=body, headers=h | {"X-Hub-Signature-256": _sign(body)})
        assert r2.json()["status"] == "duplicate"
        sid = r.json()["scan_id"]
        for _ in range(300):  # the PR scan runs in the background
            st = client.get(f"/scans/{sid}", headers={"X-API-Key": "test-key"}).json()
            if st["status"] != "running":
                break
            time.sleep(0.2)
        assert st["status"] == "completed" and st["decision"]["decision"] == "approve"
        assert client.get("/scans", headers={"X-API-Key": "wrong"}).status_code == 401


def test_prometheus_metrics_endpoint(fresh_memory):
    """/metrics: API key required (Bearer for Prometheus), aggregate counts only, valid exposition format."""
    from fastapi.testclient import TestClient

    from common.memory import get_memory
    from services.orchestrator import metrics
    from services.orchestrator.main import app

    mem = get_memory()
    mem.update_run("s1", "local:secret_repo", mode="pr", status="completed", created_at="2026-12-17T10:00:00+00:00",
                   duration_s=12.5, tokens={"total_tokens": 900}, rejected=2, gate={"decision": "block"},
                   summary={"total": 3, "by_severity": {"critical": 1, "minor": 2}, "by_category": {"vulnerability": 3}})
    mem.update_run("s2", "local:secret_repo", mode="full", status="running")
    metrics._PROM_CACHE.update(at=0.0, text="")
    with TestClient(app) as client:
        assert client.get("/metrics").status_code == 401
        assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
        r = client.get("/metrics", headers={"Authorization": "Bearer test-key"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain; version=0.0.4")
    body = r.text
    assert 'codeguardian_scans{mode="pr",status="completed"} 1' in body
    assert "codeguardian_scans_running 1" in body
    assert 'codeguardian_pr_decisions{decision="block"} 1' in body
    assert 'codeguardian_findings{severity="critical"} 1' in body
    assert "codeguardian_validator_rejected 2" in body and "codeguardian_tokens_sum 900" in body
    assert "codeguardian_scan_duration_seconds_count 1" in body
    assert "secret_repo" not in body  # no repo names leak to the scrape target
    for line in body.splitlines():  # every sample line is "<name>{labels} <number>"
        if not line.startswith("#"):
            float(line.rsplit(" ", 1)[1])


def test_webhook_fails_closed_without_secret(monkeypatch):
    from fastapi.testclient import TestClient

    from services.orchestrator.main import app

    monkeypatch.setenv("WEBHOOK_SECRET", "")
    reset_settings()
    with TestClient(app) as client:
        assert client.post("/webhooks/github", content=b"{}", headers={"X-GitHub-Event": "ping"}).status_code == 503


async def test_state_never_reports_a_final_status_without_its_trace(fresh_memory):
    """Regression (Azure smoke test): status was persisted before the A2A trace, so a poller could read
    'awaiting_review' with an empty trace. The stored record now carries both, and state() is accurate on 'running'."""
    from common.memory import get_memory

    orch = Orchestrator(InMemorySaver())
    sid = await orch.start("local:pr", None, "pr", {}, {"owner": "demo", "repo": "race", "number": 1}, wait=False)
    seen_final_without_trace = False
    while True:
        st = await orch.state(sid)
        if st["status"] not in ("running", "queued") and not st["trace"]:
            seen_final_without_trace = True
        if not st["running"]:
            break
        await asyncio.sleep(0.05)
    stored = get_memory().get_run(sid)
    assert not seen_final_without_trace and st["status"] == "awaiting_review"
    assert {t["agent"] for t in stored["trace"]} >= {"scanner", "validator", "report", "report-validator", "pr-gate"}
