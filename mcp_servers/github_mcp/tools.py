"""github-mcp tools: PR reads (read-only credential) and check/review writes (separate write scope)."""
from __future__ import annotations

import re

from mcp_servers.github_mcp.backend import backend

NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,100}$")
VALID_EVENTS = {"APPROVE", "REQUEST_CHANGES", "COMMENT"}
VALID_STATUS = {"queued", "in_progress", "completed"}
VALID_CONCLUSIONS = {"success", "failure", "neutral", "cancelled", "timed_out", "action_required", None}


def _check(owner: str, repo: str) -> None:
    if not (NAME_RE.match(owner) and NAME_RE.match(repo)):
        raise ValueError("invalid owner/repo")


def get_pr(owner: str, repo: str, number: int) -> dict:
    """Return PR metadata: head sha, refs, clone url, title and author."""
    _check(owner, repo)
    return backend().get_pr(owner, repo, int(number))


def get_pr_files(owner: str, repo: str, number: int) -> dict:
    """List files changed in a PR with status and patch."""
    _check(owner, repo)
    return {"files": backend().get_pr_files(owner, repo, int(number))}


def get_pr_diff(owner: str, repo: str, number: int) -> dict:
    """Return the unified diff of a PR."""
    _check(owner, repo)
    return {"diff": backend().get_pr_diff(owner, repo, int(number))}


def create_check_run(owner: str, repo: str, head_sha: str, name: str = "CodeGuardian AI", status: str = "in_progress",
                     details_url: str | None = None) -> dict:
    """Create a check run on the PR head commit."""
    _check(owner, repo)
    if status not in VALID_STATUS:
        raise ValueError("invalid status")
    return backend().create_check_run(owner, repo, head_sha, name, status, details_url)


def update_check_run(owner: str, repo: str, check_run_id: int, status: str, conclusion: str | None = None,
                     title: str = "CodeGuardian AI", summary: str = "", annotations: list[dict] | None = None) -> dict:
    """Update a check run (status/conclusion, summary markdown and line annotations)."""
    _check(owner, repo)
    if status not in VALID_STATUS or conclusion not in VALID_CONCLUSIONS:
        raise ValueError("invalid status/conclusion")
    return backend().update_check_run(owner, repo, int(check_run_id), status, conclusion, title, summary,
                                      annotations or [])


def submit_review(owner: str, repo: str, number: int, event: str, body: str, commit_id: str | None = None) -> dict:
    """Submit a PR review: APPROVE, REQUEST_CHANGES or COMMENT."""
    _check(owner, repo)
    if event not in VALID_EVENTS:
        raise ValueError("invalid review event")
    return backend().submit_review(owner, repo, int(number), event, body, commit_id)


def post_comment(owner: str, repo: str, number: int, body: str) -> dict:
    """Post a comment on the PR conversation."""
    _check(owner, repo)
    return backend().post_comment(owner, repo, int(number), body)


TOOLS = {
    "get_pr": get_pr,
    "get_pr_files": get_pr_files,
    "get_pr_diff": get_pr_diff,
    "create_check_run": create_check_run,
    "update_check_run": update_check_run,
    "submit_review": submit_review,
    "post_comment": post_comment,
}
