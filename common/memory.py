"""Long-term memory (section 4.5): findings history, feedback, runs, overrides.

Backends: Azure Cosmos DB (NoSQL, every container partitioned by /repo) or SQLite (USE_MOCKS=true).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

from common.config import get_settings
from common.models import Feedback, Finding, utcnow

CONTAINERS = ("findings", "feedback", "runs", "overrides", "deliveries")


def repo_key(repo_url: str) -> str:
    """Normalise a repository URL to a stable key (github.com/owner/repo or local:name)."""
    r = repo_url.strip().removesuffix(".git").rstrip("/")
    for prefix in ("https://", "http://"):
        r = r.removeprefix(prefix)
    return r.lower()


def _doc_id(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]


class SQLiteBackend:
    def __init__(self, path: Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            for c in CONTAINERS:
                self.conn.execute(f"CREATE TABLE IF NOT EXISTS {c} (id TEXT PRIMARY KEY, repo TEXT, "
                                  "created_at TEXT, data TEXT)")
                self.conn.execute(f"CREATE INDEX IF NOT EXISTS ix_{c}_repo ON {c}(repo)")
            self.conn.commit()

    def upsert(self, container: str, doc: dict) -> None:
        assert container in CONTAINERS
        with self.lock:
            self.conn.execute(f"INSERT OR REPLACE INTO {container} (id, repo, created_at, data) VALUES (?,?,?,?)",
                              (doc["id"], doc.get("repo", ""), doc.get("created_at", utcnow()), json.dumps(doc)))
            self.conn.commit()

    def get(self, container: str, doc_id: str, repo: str | None = None) -> dict | None:
        assert container in CONTAINERS
        with self.lock:
            row = self.conn.execute(f"SELECT data FROM {container} WHERE id = ?", (doc_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def query(self, container: str, repo: str | None = None, limit: int = 1000) -> list[dict]:
        assert container in CONTAINERS
        with self.lock:
            if repo is None:
                rows = self.conn.execute(f"SELECT data FROM {container} ORDER BY created_at DESC LIMIT ?",
                                         (limit,)).fetchall()
            else:
                rows = self.conn.execute(f"SELECT data FROM {container} WHERE repo = ? ORDER BY created_at DESC "
                                         "LIMIT ?", (repo, limit)).fetchall()
        return [json.loads(r[0]) for r in rows]


class CosmosBackend:
    def __init__(self, endpoint: str, database: str) -> None:
        from azure.cosmos import CosmosClient, PartitionKey

        from common.azure_auth import cosmos_credential

        client = CosmosClient(endpoint, credential=cosmos_credential())
        self.db = client.get_database_client(database)
        self.containers = {}
        for c in CONTAINERS:
            try:
                self.containers[c] = self.db.create_container_if_not_exists(id=c, partition_key=PartitionKey("/repo"))
            except Exception:  # data-plane RBAC cannot create containers: they are created by Bicep
                self.containers[c] = self.db.get_container_client(c)

    def upsert(self, container: str, doc: dict) -> None:
        doc.setdefault("repo", "")
        doc.setdefault("created_at", utcnow())
        self.containers[container].upsert_item(doc)

    def get(self, container: str, doc_id: str, repo: str | None = None) -> dict | None:
        c = self.containers[container]
        if repo is not None:
            try:
                return c.read_item(doc_id, partition_key=repo)
            except Exception:
                return None
        items = list(c.query_items("SELECT * FROM c WHERE c.id = @id", parameters=[{"name": "@id", "value": doc_id}],
                                   enable_cross_partition_query=True))
        return items[0] if items else None

    def query(self, container: str, repo: str | None = None, limit: int = 1000) -> list[dict]:
        c = self.containers[container]
        if repo is None:
            q = c.query_items(f"SELECT TOP {int(limit)} * FROM c ORDER BY c.created_at DESC",
                              enable_cross_partition_query=True)
        else:
            q = c.query_items(f"SELECT TOP {int(limit)} * FROM c WHERE c.repo = @r ORDER BY c.created_at DESC",
                              parameters=[{"name": "@r", "value": repo}], partition_key=repo)
        return [{k: v for k, v in d.items() if not k.startswith("_")} for d in q]


class MemoryStore:
    def __init__(self, backend: SQLiteBackend | CosmosBackend) -> None:
        self.b = backend

    # ---------------- runs
    def record_run(self, run: dict[str, Any]) -> None:
        doc = dict(run)
        doc["id"] = run["scan_id"]
        doc["repo"] = repo_key(run.get("repo", ""))
        doc.setdefault("created_at", utcnow())
        doc["updated_at"] = utcnow()
        self.b.upsert("runs", doc)

    def update_run(self, scan_id: str, repo: str, **fields: Any) -> dict:
        """Merge fields into a run record (creating it if needed)."""
        doc = self.get_run(scan_id) or {"scan_id": scan_id, "repo": repo, "created_at": utcnow()}
        doc.update(fields)
        doc["scan_id"], doc["id"], doc["updated_at"] = scan_id, scan_id, utcnow()
        doc["repo"] = repo_key(repo)
        self.b.upsert("runs", doc)
        return doc

    def get_run(self, scan_id: str) -> dict | None:
        return self.b.get("runs", scan_id)

    def list_runs(self, repo: str | None = None, limit: int = 100) -> list[dict]:
        return self.b.query("runs", repo_key(repo) if repo else None, limit)

    def previous_fingerprints(self, repo: str, exclude_scan: str | None = None) -> set[str] | None:
        """Fingerprints of the latest completed full scan of the repo (None if never scanned)."""
        for run in self.list_runs(repo, 200):
            if run.get("scan_id") != exclude_scan and run.get("mode") == "full" and run.get("status") == "completed":
                return set(run.get("fingerprints", []))
        return None

    # ---------------- findings history
    def save_findings(self, repo: str, scan_id: str, findings: list[Finding]) -> None:
        rk = repo_key(repo)
        for f in findings:
            did = _doc_id(rk, f.fingerprint or f.id)
            existing = self.b.get("findings", did, rk)
            doc = {"id": did, "repo": rk, "fingerprint": f.fingerprint, "last_scan": scan_id,
                   "first_seen": (existing or {}).get("first_seen", utcnow()), "last_seen": utcnow(),
                   "times_seen": (existing or {}).get("times_seen", 0) + 1, "fix_status": "open",
                   "finding": f.model_dump(mode="json"), "created_at": (existing or {}).get("created_at", utcnow())}
            self.b.upsert("findings", doc)

    def mark_fixed(self, repo: str, fingerprints: set[str]) -> None:
        rk = repo_key(repo)
        for fp in fingerprints:
            did = _doc_id(rk, fp)
            doc = self.b.get("findings", did, rk)
            if doc:
                doc["fix_status"] = "fixed"
                doc["fixed_at"] = utcnow()
                self.b.upsert("findings", doc)

    def findings_history(self, repo: str, limit: int = 1000) -> list[dict]:
        return self.b.query("findings", repo_key(repo), limit)

    def tag_findings(self, repo: str, findings: list[Finding], scan_id: str | None = None) -> list[dict]:
        """Set status new/existing on findings; return previous findings now fixed."""
        prev = self.previous_fingerprints(repo, exclude_scan=scan_id)
        current = {f.fingerprint for f in findings}
        for f in findings:
            f.status = "existing" if prev and f.fingerprint in prev else "new"
        if not prev:
            return []
        fixed_fps = prev - current
        hist = {d.get("fingerprint"): d for d in self.findings_history(repo)}
        return [hist[fp]["finding"] for fp in fixed_fps if fp in hist]

    # ---------------- feedback (developer decisions)
    def add_feedback(self, fb: Feedback) -> dict:
        rk = repo_key(fb.repo)
        doc = fb.model_dump(mode="json")
        doc.update({"id": _doc_id(rk, fb.fingerprint), "repo": rk})
        self.b.upsert("feedback", doc)
        return doc

    def list_feedback(self, repo: str) -> list[dict]:
        return self.b.query("feedback", repo_key(repo))

    def feedback_index(self, repo: str) -> dict[str, dict]:
        return {d["fingerprint"]: d for d in self.list_feedback(repo)}

    # ---------------- overrides (PR gate human decisions)
    def add_override(self, repo: str, pr_number: int, scan_id: str, user: str, reason: str) -> dict:
        rk = repo_key(repo)
        doc = {"id": _doc_id(rk, str(pr_number), scan_id), "repo": rk, "pr_number": pr_number, "scan_id": scan_id,
               "user": user, "reason": reason, "created_at": utcnow()}
        self.b.upsert("overrides", doc)
        return doc

    def list_overrides(self, repo: str | None = None) -> list[dict]:
        return self.b.query("overrides", repo_key(repo) if repo else None)

    # ---------------- webhook delivery de-duplication
    def seen_delivery(self, delivery_id: str) -> bool:
        did = _doc_id("delivery", delivery_id)
        if self.b.get("deliveries", did, "github"):
            return True
        self.b.upsert("deliveries", {"id": did, "repo": "github", "delivery_id": delivery_id})
        return False


@lru_cache(maxsize=1)
def get_memory() -> MemoryStore:
    s = get_settings()
    if s.use_mocks or not s.cosmos_endpoint:
        return MemoryStore(SQLiteBackend(s.sqlite_path))
    return MemoryStore(CosmosBackend(s.cosmos_endpoint, s.cosmos_db))
