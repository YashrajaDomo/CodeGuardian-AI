"""GitHub backends: REST (GitHub App or tokens, least privilege) and a local mock for offline runs.

Read operations use the read-only credential; write operations (checks, reviews, comments) use the
GitHub App installation token or a separate write token, never the read token.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from common.config import ROOT_DIR, get_settings
from common.models import utcnow

FIXTURES = ROOT_DIR / "evaluation" / "pr_fixtures"


class GitHubREST:
    def __init__(self) -> None:
        self.s = get_settings()
        self._inst_tokens: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    # ---------------- auth
    def _app_jwt(self) -> str:
        import jwt

        now = int(time.time())
        key = self.s.secret("GITHUB_PRIVATE_KEY").replace("\\n", "\n")
        return jwt.encode({"iat": now - 60, "exp": now + 540, "iss": self.s.secret("GITHUB_APP_ID")}, key,
                          algorithm="RS256")

    def _installation_token(self, owner: str, repo: str) -> str:
        cache_key = f"{owner}/{repo}"
        with self._lock:
            tok = self._inst_tokens.get(cache_key)
            if tok and tok[1] > time.time() + 60:
                return tok[0]
        headers = {"Authorization": f"Bearer {self._app_jwt()}", "Accept": "application/vnd.github+json"}
        with httpx.Client(base_url=self.s.github_api_url, headers=headers, timeout=30) as c:
            inst = c.get(f"/repos/{owner}/{repo}/installation")
            inst.raise_for_status()
            r = c.post(f"/app/installations/{inst.json()['id']}/access_tokens")
            r.raise_for_status()
        token = r.json()["token"]
        with self._lock:
            self._inst_tokens[cache_key] = (token, time.time() + 3300)
        return token

    def _token(self, owner: str, repo: str, write: bool) -> str:
        if self.s.secret("GITHUB_APP_ID") and self.s.secret("GITHUB_PRIVATE_KEY"):
            return self._installation_token(owner, repo)
        token = self.s.secret("GITHUB_WRITE_TOKEN" if write else "GITHUB_READ_TOKEN")
        if not token:
            raise PermissionError(f"no GitHub {'write' if write else 'read'} credential configured")
        return token

    def _client(self, owner: str, repo: str, write: bool, accept: str = "application/vnd.github+json") -> httpx.Client:
        return httpx.Client(base_url=self.s.github_api_url, timeout=30, headers={
            "Authorization": f"Bearer {self._token(owner, repo, write)}", "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "codeguardian-ai"})

    # ---------------- reads
    def get_pr(self, owner: str, repo: str, number: int) -> dict:
        with self._client(owner, repo, False) as c:
            r = c.get(f"/repos/{owner}/{repo}/pulls/{number}")
            r.raise_for_status()
            d = r.json()
        return {"number": number, "title": d["title"], "head_sha": d["head"]["sha"], "head_ref": d["head"]["ref"],
                "base_ref": d["base"]["ref"], "clone_url": d["head"]["repo"]["clone_url"],
                "html_url": d["html_url"], "author": d["user"]["login"]}

    def get_pr_files(self, owner: str, repo: str, number: int) -> list[dict]:
        files, page = [], 1
        with self._client(owner, repo, False) as c:
            while True:
                r = c.get(f"/repos/{owner}/{repo}/pulls/{number}/files", params={"per_page": 100, "page": page})
                r.raise_for_status()
                batch = r.json()
                files += [{"filename": f["filename"], "status": f["status"], "additions": f["additions"],
                           "deletions": f["deletions"], "patch": f.get("patch", "")} for f in batch]
                if len(batch) < 100 or page >= 30:
                    break
                page += 1
        return files

    def get_pr_diff(self, owner: str, repo: str, number: int) -> str:
        with self._client(owner, repo, False, accept="application/vnd.github.v3.diff") as c:
            r = c.get(f"/repos/{owner}/{repo}/pulls/{number}")
            r.raise_for_status()
            return r.text

    # ---------------- writes
    def create_check_run(self, owner: str, repo: str, head_sha: str, name: str, status: str,
                         details_url: str | None = None) -> dict:
        body: dict[str, Any] = {"name": name, "head_sha": head_sha, "status": status}
        if details_url:
            body["details_url"] = details_url
        with self._client(owner, repo, True) as c:
            r = c.post(f"/repos/{owner}/{repo}/check-runs", json=body)
            r.raise_for_status()
            return {"id": r.json()["id"], "status": status}

    def update_check_run(self, owner: str, repo: str, check_run_id: int, status: str, conclusion: str | None,
                         title: str, summary: str, annotations: list[dict]) -> dict:
        with self._client(owner, repo, True) as c:
            chunks = [annotations[i:i + 50] for i in range(0, len(annotations), 50)] or [[]]
            for i, chunk in enumerate(chunks):
                body: dict[str, Any] = {"output": {"title": title, "summary": summary[:65000], "annotations": chunk}}
                if i == len(chunks) - 1:
                    body["status"] = status
                    if conclusion:
                        body["conclusion"] = conclusion
                r = c.patch(f"/repos/{owner}/{repo}/check-runs/{check_run_id}", json=body)
                r.raise_for_status()
        return {"id": check_run_id, "status": status, "conclusion": conclusion}

    def submit_review(self, owner: str, repo: str, number: int, event: str, body: str, commit_id: str | None) -> dict:
        payload: dict[str, Any] = {"event": event, "body": body}
        if commit_id:
            payload["commit_id"] = commit_id
        with self._client(owner, repo, True) as c:
            r = c.post(f"/repos/{owner}/{repo}/pulls/{number}/reviews", json=payload)
            r.raise_for_status()
            return {"id": r.json()["id"], "event": event}

    def post_comment(self, owner: str, repo: str, number: int, body: str) -> dict:
        with self._client(owner, repo, True) as c:
            r = c.post(f"/repos/{owner}/{repo}/issues/{number}/comments", json={"body": body})
            r.raise_for_status()
            return {"id": r.json()["id"]}


class GitHubMock:
    """Offline GitHub: PRs come from evaluation/pr_fixtures/<number>/, writes go to DATA_DIR/github_mock."""

    def __init__(self) -> None:
        self.out = Path(get_settings().data_dir) / "github_mock"
        self.out.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _fixture(self, number: int) -> Path:
        p = FIXTURES / str(int(number))
        if not p.is_dir():
            raise FileNotFoundError(f"PR fixture {number} not found")
        return p

    def _log(self, kind: str, owner: str, repo: str, data: dict) -> dict:
        with self._lock:
            path = self.out / f"{owner}__{repo}.json"
            events = json.loads(path.read_text()) if path.exists() else []
            data = {"kind": kind, "at": utcnow(), **data}
            if kind == "check_run":
                data["id"] = len([e for e in events if e["kind"] == "check_run"]) + 1
            events.append(data)
            path.write_text(json.dumps(events, indent=2))
        return data

    def events(self, owner: str, repo: str) -> list[dict]:
        path = self.out / f"{owner}__{repo}.json"
        return json.loads(path.read_text()) if path.exists() else []

    def get_pr(self, owner: str, repo: str, number: int) -> dict:
        meta = json.loads((self._fixture(number) / "pr.json").read_text())
        return {"number": number, "clone_url": f"local:pr_fixtures/{number}/head", **meta}

    def get_pr_files(self, owner: str, repo: str, number: int) -> list[dict]:
        meta = json.loads((self._fixture(number) / "pr.json").read_text())
        return meta["files"]

    def get_pr_diff(self, owner: str, repo: str, number: int) -> str:
        p = self._fixture(number) / "pr.diff"
        return p.read_text() if p.exists() else ""

    def create_check_run(self, owner: str, repo: str, head_sha: str, name: str, status: str,
                         details_url: str | None = None) -> dict:
        d = self._log("check_run", owner, repo, {"name": name, "head_sha": head_sha, "status": status})
        return {"id": d["id"], "status": status}

    def update_check_run(self, owner: str, repo: str, check_run_id: int, status: str, conclusion: str | None,
                         title: str, summary: str, annotations: list[dict]) -> dict:
        self._log("check_run_update", owner, repo, {"check_run_id": check_run_id, "status": status,
                                                    "conclusion": conclusion, "title": title, "summary": summary,
                                                    "annotations": annotations})
        return {"id": check_run_id, "status": status, "conclusion": conclusion}

    def submit_review(self, owner: str, repo: str, number: int, event: str, body: str, commit_id: str | None) -> dict:
        d = self._log("review", owner, repo, {"number": number, "event": event, "body": body, "commit_id": commit_id})
        return {"id": d["at"], "event": event}

    def post_comment(self, owner: str, repo: str, number: int, body: str) -> dict:
        d = self._log("comment", owner, repo, {"number": number, "body": body})
        return {"id": d["at"]}


_backend: GitHubREST | GitHubMock | None = None


def backend() -> GitHubREST | GitHubMock:
    global _backend
    if _backend is None:
        _backend = GitHubMock() if get_settings().github_mock else GitHubREST()
    return _backend


def reset_backend() -> None:
    global _backend
    _backend = None
