"""Feedback and memory API (Phase 7): developers mark findings as false positive, accepted risk or fixed."""
from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from common.config import get_settings
from common.memory import get_memory, repo_key
from common.models import Feedback, FeedbackDecision


def require_api_key(x_api_key: str = Header(default="")) -> None:
    expected = get_settings().api_key
    if expected and not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="invalid API key")


router = APIRouter(dependencies=[Depends(require_api_key)], tags=["memory"])


class FeedbackIn(BaseModel):
    repo: str = Field(description="Repository URL or key")
    fingerprint: str
    decision: FeedbackDecision
    reason: str = Field(min_length=3, max_length=1000)
    user: str = Field(min_length=1, max_length=200)
    finding_id: str | None = None
    rule_id: str | None = None
    file_path: str | None = None
    title: str | None = None
    concept: str | None = None


@router.post("/feedback", status_code=201)
def add_feedback(body: FeedbackIn) -> dict:
    fb = Feedback(**body.model_dump(exclude={"title", "concept"}))
    doc = get_memory().add_feedback(fb)
    try:  # semantic memory of the human decision (used as context for similar future findings)
        from rag.store import get_store

        get_store(get_settings().search_memory_index).upsert([{
            "id": f"fb-{body.fingerprint}", "content": f"Decision: {body.decision.value}. {body.title or ''} "
                                                       f"{body.file_path or ''}. Reason: {body.reason}",
            "source": "feedback", "title": body.title or body.fingerprint, "topic": "feedback", "language": "python",
            "repo": repo_key(body.repo), "fingerprint": body.fingerprint, "concept": body.concept or ""}])
    except Exception:
        pass
    return doc


@router.get("/feedback")
def list_feedback(repo: str = Query(...)) -> list[dict]:
    return get_memory().list_feedback(repo)


@router.get("/memory/findings")
def findings_history(repo: str = Query(...), limit: int = Query(500, le=5000)) -> list[dict]:
    return get_memory().findings_history(repo, limit)


@router.get("/memory/runs")
def runs(repo: str | None = None, limit: int = Query(100, le=1000)) -> list[dict]:
    return get_memory().list_runs(repo, limit)
