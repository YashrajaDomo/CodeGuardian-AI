"""GitHub webhook (guide Phase 10): verify HMAC first, accept only pull_request opened/synchronize/reopened,
de-duplicate by delivery id, then start a PR-mode scan and return quickly (202)."""
from __future__ import annotations

import hashlib
import hmac
import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from common.config import get_settings
from common.logging import get_logger, log
from common.memory import get_memory

logger = get_logger("orchestrator.webhook")
router = APIRouter(tags=["github"])
PR_ACTIONS = {"opened", "synchronize", "reopened"}


def verify_signature(secret: str, body: bytes, signature: str) -> bool:
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature or "", expected)


@router.post("/webhooks/github")
async def github_webhook(request: Request) -> JSONResponse:
    secret = get_settings().secret("WEBHOOK_SECRET")
    if not secret:  # fail closed: never accept unsigned webhooks
        raise HTTPException(status_code=503, detail="webhook secret not configured")
    body = await request.body()
    if not verify_signature(secret, body, request.headers.get("X-Hub-Signature-256", "")):
        raise HTTPException(status_code=401, detail="bad signature")
    event = request.headers.get("X-GitHub-Event", "")
    delivery = request.headers.get("X-GitHub-Delivery", "")
    if event == "ping":
        return JSONResponse({"status": "pong"})
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="invalid JSON") from exc
    if event != "pull_request" or payload.get("action") not in PR_ACTIONS:
        return JSONResponse({"status": "ignored", "event": event, "action": payload.get("action")})
    if delivery and get_memory().seen_delivery(delivery):
        return JSONResponse({"status": "duplicate", "delivery": delivery})
    pr, repo = payload["pull_request"], payload["repository"]
    owner, name = repo["full_name"].split("/", 1)
    pr_info = {"owner": owner, "repo": name, "number": int(pr["number"]), "head_sha": pr["head"]["sha"],
               "title": pr.get("title"), "html_url": pr.get("html_url"), "author": (pr.get("user") or {}).get("login"),
               "base_ref": pr["base"]["ref"], "head_ref": pr["head"]["ref"], "delivery": delivery}
    orch = request.app.state.orch
    scan_id = await orch.start(repo.get("clone_url") or repo["html_url"], pr["head"]["sha"], "pr", {}, pr_info)
    log(logger, "PR scan started", scan_id=scan_id, repo=repo["full_name"], pr=pr["number"])
    return JSONResponse({"status": "accepted", "scan_id": scan_id}, status_code=202)
