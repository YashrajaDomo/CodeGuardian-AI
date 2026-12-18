"""Orchestrator API (guide Phases 8-10): scans, live events (SSE), reports, PR gate + overrides, agents,
memory, metrics, evaluation and the GitHub webhook. Run: uvicorn services.orchestrator.main:app --port 8080
"""
from __future__ import annotations

import asyncio
import hmac
import json
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from common.a2a import AGENTS, agent_url, fetch_card
from common.config import get_settings
from common.logging import get_logger
from common.memory import get_memory
from services.orchestrator import feedback_api, metrics
from services.orchestrator.events import TERMINAL, bus
from services.orchestrator.runner import Orchestrator
from services.orchestrator.webhook import router as webhook_router

logger = get_logger("orchestrator")


@asynccontextmanager
async def lifespan(app: FastAPI):
    from common.checkpoint import get_async_checkpointer
    from common.telemetry import configure, instrument_app

    configure("orchestrator")  # App Insights in Azure; local SDK provider (+ Jaeger via OTLP) otherwise
    instrument_app(app, excluded_urls="health,events,metrics$")
    saver = await get_async_checkpointer()
    app.state.orch = Orchestrator(saver)
    try:
        yield
    finally:
        await saver.conn.close()


app = FastAPI(title="CodeGuardian AI Orchestrator", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[get_settings().ui_base_url, "http://localhost:5173",
                                                  "http://localhost:8081"],
                   allow_methods=["*"], allow_headers=["*"])


def require_key(x_api_key: str = Header(default=""), key: str = Query(default=""),
                authorization: str = Header(default="")) -> None:
    """API key from the X-API-Key header, ?key= (EventSource / download links) or `Authorization: Bearer` (Prometheus)."""
    expected = get_settings().api_key
    bearer = authorization[7:].strip() if authorization[:7].lower() == "bearer " else ""
    if expected and not any(hmac.compare_digest(v, expected) for v in (x_api_key, key, bearer)):
        raise HTTPException(status_code=401, detail="invalid API key")


app.include_router(webhook_router)
app.include_router(feedback_api.router)
auth = [Depends(require_key)]


class ScanIn(BaseModel):
    repo_url: str = Field(description="https://github.com/owner/repo or local:<folder>")
    ref: str | None = None
    mode: Literal["full", "pr"] = "full"
    pr: dict | None = Field(default=None, description="PR mode via API: {owner, repo, number}")
    options: dict = Field(default_factory=dict, description="use_rag, prompt_version, baseline, groups, timeout_s")


class OverrideIn(BaseModel):
    user: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=10, max_length=2000)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "orchestrator", "mocks": get_settings().use_mocks}


@app.get("/config", dependencies=auth)
def config() -> dict:
    s = get_settings()
    from common.llm import model_name

    return {"use_mocks": s.use_mocks, "model": model_name(), "prompt_version": s.prompt_version, "use_rag": s.use_rag,
            "scan_timeout_seconds": s.scan_timeout_seconds, "max_files": s.max_files,
            "agents": {a: ("a2a" if agent_url(a) else "in-process") for a in AGENTS},
            "foundry_validator": bool(s.foundry_project_endpoint and s.foundry_agent_id)}


# --------------------------------------------------------------------------- scans
@app.post("/scans", status_code=202, dependencies=auth)
async def create_scan(body: ScanIn, request: Request) -> dict:
    opts = dict(body.options)
    if opts.get("break_report") and not get_settings().use_mocks:
        raise HTTPException(400, "break_report is a test-only option (USE_MOCKS=true)")
    pr = None
    if body.mode == "pr":
        if not body.pr or not {"owner", "repo", "number"} <= set(body.pr):
            raise HTTPException(400, "PR mode needs pr={owner, repo, number}")
        pr = {k: body.pr[k] for k in ("owner", "repo", "number")}
    scan_id = await request.app.state.orch.start(body.repo_url, body.ref, body.mode, opts, pr)
    return {"scan_id": scan_id, "status": "running"}


@app.get("/scans", dependencies=auth)
def list_scans(limit: int = Query(50, le=500), mode: str | None = None) -> list[dict]:
    runs = get_memory().list_runs(None, limit)
    return [metrics.light_run(r) for r in runs if not mode or r.get("mode") == mode]


@app.get("/scans/{scan_id}", dependencies=auth)
async def get_scan(scan_id: str, request: Request) -> dict:
    try:
        st = await request.app.state.orch.state(scan_id)
    except KeyError as exc:
        raise HTTPException(404, "scan not found") from exc
    st.pop("fingerprints", None)
    return st


@app.get("/scans/{scan_id}/events", dependencies=auth)
async def scan_events(scan_id: str, request: Request, since: int = 0) -> EventSourceResponse:
    run = get_memory().get_run(scan_id)
    if not run:
        raise HTTPException(404, "scan not found")
    if run.get("events"):
        bus.load(scan_id, run["events"])

    async def gen():
        seq = since
        while True:
            for ev in bus.since(scan_id, seq):
                seq = ev["seq"] + 1
                yield {"event": ev["type"], "id": str(ev["seq"]), "data": json.dumps(ev)}
                if ev["type"] == "run_finished" and ev.get("status") in TERMINAL:
                    return
            if await request.is_disconnected():
                return
            if scan_id not in request.app.state.orch.tasks and not bus.since(scan_id, seq):
                cur = (get_memory().get_run(scan_id) or {}).get("status")
                if cur in TERMINAL:
                    yield {"event": "run_finished", "data": json.dumps({"type": "run_finished", "status": cur})}
                    return
            await bus.wait(scan_id, timeout=10)

    return EventSourceResponse(gen(), ping=15)


@app.get("/scans/{scan_id}/report", dependencies=auth)
def scan_report(scan_id: str) -> JSONResponse:
    from common.storage import get_storage

    data = get_storage().get(f"{scan_id}.json")
    if data is None:
        raise HTTPException(404, "report not found")
    return JSONResponse(json.loads(data))


@app.get("/reports/{name}", dependencies=auth)
def report_file(name: str, download: bool = False) -> Response:
    from common.storage import get_storage

    if "/" in name or "\\" in name or name.rsplit(".", 1)[-1] not in ("html", "pdf", "json"):
        raise HTTPException(400, "invalid report name")
    data = get_storage().get(name)
    if data is None:
        raise HTTPException(404, "report not found")
    media = {"html": "text/html; charset=utf-8", "pdf": "application/pdf", "json": "application/json"}[
        name.rsplit(".", 1)[-1]]
    headers = {"Content-Disposition": f'attachment; filename="{name}"'} if download else {}
    headers["Content-Security-Policy"] = "default-src 'self' 'unsafe-inline' data:; frame-ancestors *"
    return Response(data, media_type=media, headers=headers)


# --------------------------------------------------------------------------- PR gate
@app.get("/prs", dependencies=auth)
def list_prs(limit: int = Query(100, le=1000)) -> list[dict]:
    out = []
    for r in get_memory().list_runs(None, limit):
        if r.get("mode") != "pr":
            continue
        lr = metrics.light_run(r)
        lr["decision"] = r.get("gate") or r.get("decision")
        out.append(lr)
    return out


def _check_reviewer(user: str) -> None:
    allowed = [u.strip().lower() for u in get_settings().pr_reviewers.split(",") if u.strip()]
    if allowed and user.lower() not in allowed:
        raise HTTPException(403, f"{user} is not an authorised reviewer")


@app.post("/prs/{scan_id}/override", dependencies=auth)
async def override_pr(scan_id: str, body: OverrideIn, request: Request) -> dict:
    _check_reviewer(body.user)
    try:
        return await request.app.state.orch.resume(scan_id, {"action": "approve", "user": body.user,
                                                             "reason": body.reason})
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/prs/{scan_id}/reject", dependencies=auth)
async def reject_pr(scan_id: str, body: OverrideIn, request: Request) -> dict:
    _check_reviewer(body.user)
    try:
        return await request.app.state.orch.resume(scan_id, {"action": "reject", "user": body.user,
                                                             "reason": body.reason})
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/github/mock/{owner}/{repo}", dependencies=auth)
def github_mock_log(owner: str, repo: str) -> list[dict]:
    """What the PR gate posted to (mock) GitHub: check runs, annotations, reviews, comments."""
    from mcp_servers.github_mcp.backend import GitHubMock, backend

    b = backend()
    if not isinstance(b, GitHubMock):
        raise HTTPException(404, "GitHub mock is not active")
    return b.events(owner, repo)


# --------------------------------------------------------------------------- agents
@app.get("/agents", dependencies=auth)
async def agents() -> list[dict]:
    import httpx

    async def one(name: str) -> dict:
        info: dict = {"id": name, "url": agent_url(name) or None}
        try:
            info["card"] = await fetch_card(name)
            info["mode"] = info["card"].pop("mode", "a2a")
        except Exception as exc:
            info.update({"card": None, "mode": "a2a", "error": str(exc)})
        if info["url"]:
            try:
                async with httpx.AsyncClient(timeout=3) as c:
                    info["healthy"] = (await c.get(info["url"].rstrip("/") + "/health")).status_code == 200
            except Exception:
                info["healthy"] = False
        else:
            info["healthy"] = True
        return info

    return list(await asyncio.gather(*(one(a) for a in AGENTS)))


@app.get("/agents/traces", dependencies=auth)
def agent_traces(limit: int = Query(20, le=200)) -> list[dict]:
    out = []
    for r in get_memory().list_runs(None, limit):
        if r.get("trace"):
            out.append({"scan_id": r["scan_id"], "repo": r.get("repo"), "mode": r.get("mode"),
                        "status": r.get("status"), "created_at": r.get("created_at"), "trace": r["trace"]})
    return out


# --------------------------------------------------------------------------- memory, metrics, evaluation
@app.get("/memory/repos", dependencies=auth)
def memory_repos() -> list[dict]:
    seen: dict[str, dict] = {}
    for r in get_memory().list_runs(None, 1000):
        rep = r.get("repo")
        if rep and rep not in seen:
            seen[rep] = {"repo": rep, "last_scan": r.get("created_at"), "scans": 0}
        if rep:
            seen[rep]["scans"] += 1
    return list(seen.values())


@app.get("/memory/overrides", dependencies=auth)
def memory_overrides(repo: str | None = None) -> list[dict]:
    return get_memory().list_overrides(repo)


@app.get("/metrics", dependencies=auth, include_in_schema=False)
def prometheus_metrics() -> Response:
    """Prometheus scrape target (aggregate counts only); see monitoring/prometheus.yml."""
    return Response(metrics.prometheus_text(), media_type="text/plain; version=0.0.4; charset=utf-8")


@app.get("/metrics/dashboard", dependencies=auth)
def dashboard() -> dict:
    return metrics.dashboard()


@app.get("/evaluation", dependencies=auth)
def evaluation() -> dict:
    return metrics.evaluation()
