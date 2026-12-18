"""repo-mcp tools: sandboxed, read-only repository access (clone, list, read, search, hash)."""
from __future__ import annotations

import base64
import fnmatch
import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from common.config import get_settings

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache", "dist", "build",
             ".tox", ".ruff_cache"}
MAX_READ_LINES = 400
MAX_FILE_BYTES = get_settings().max_file_kb * 1024  # MAX_FILE_KB (default 1000 KB)
REF_RE = re.compile(r"^[A-Za-z0-9._/\-]{1,200}$")


def _root() -> Path:
    root = Path(get_settings().work_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _safe(path: str) -> Path:
    """Resolve a path inside the workspace; reject traversal or absolute escapes."""
    root = _root()
    if "\x00" in path:
        raise ValueError("Path outside workspace")
    p = (root / path).resolve()
    if p != root and root not in p.parents:
        raise ValueError("Path outside workspace")
    return p


def _repo_dir(repo: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9._\-]{1,120}", repo or ""):
        raise ValueError("invalid repo id")
    p = _safe(repo)
    if not p.is_dir():
        raise FileNotFoundError(f"repo '{repo}' is not cloned")
    return p


def _file(repo: str, path: str) -> Path:
    base = _repo_dir(repo)
    p = _safe(f"{repo}/{path}")
    if base not in p.parents:
        raise ValueError("Path outside workspace")
    return p


def _repo_id(source: str, ref: str | None) -> str:
    name = re.sub(r"[^A-Za-z0-9_\-]", "-", source.rstrip("/").split("/")[-1].removesuffix(".git"))[:60] or "repo"
    return f"{name}-{hashlib.sha256(f'{source}@{ref}'.encode()).hexdigest()[:10]}"


def _git(args: list[str], cwd: Path | None = None, extra_header: str | None = None, timeout: int = 300) -> str:
    cmd = ["git", "-c", "core.hooksPath=/dev/null", "-c", "protocol.file.allow=never", "-c", "core.symlinks=false"]
    if extra_header:
        cmd += ["-c", f"http.extraHeader={extra_header}"]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}
    out = subprocess.run(cmd + args, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env, check=False)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip()[-500:])
    return out.stdout.strip()


def clone_repo(url: str, ref: str | None = None) -> dict:
    """Clone a repository (https on an allowed host, or local:<folder> under LOCAL_REPOS_ROOT) into the
    sandboxed workspace. `ref` may be a branch, tag or commit sha. Returns the repo id used by other tools."""
    s = get_settings()
    if ref and not REF_RE.fullmatch(ref):
        raise ValueError("invalid ref")
    repo = _repo_id(url, ref)
    dest = _safe(repo)
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    if url.startswith("local:"):
        src_root = Path(s.local_repos_root).resolve()
        src = (src_root / url.removeprefix("local:")).resolve()
        if src_root not in src.parents or not src.is_dir():
            raise ValueError("local source must be a folder under LOCAL_REPOS_ROOT")
        shutil.copytree(src, dest, ignore=shutil.ignore_patterns(*SKIP_DIRS), symlinks=False)
        commit = "local-" + _tree_hash(dest)[:12]
    else:
        parsed = urlparse(url)
        allowed = {h.strip().lower() for h in s.allowed_git_hosts.split(",") if h.strip()}
        if parsed.scheme != "https" or (parsed.hostname or "").lower() not in allowed or parsed.username:
            raise ValueError(f"only https URLs on {sorted(allowed)} are allowed")
        token = s.secret("GITHUB_READ_TOKEN")
        header = None
        if token:
            header = "Authorization: Basic " + base64.b64encode(f"x-access-token:{token}".encode()).decode()
        dest.mkdir(parents=True)
        _git(["init", "-q"], cwd=dest)
        _git(["remote", "add", "origin", url], cwd=dest)
        _git(["fetch", "-q", "--depth", "1", "origin", ref or "HEAD"], cwd=dest, extra_header=header)
        _git(["checkout", "-q", "FETCH_HEAD"], cwd=dest)
        commit = _git(["rev-parse", "HEAD"], cwd=dest)
        shutil.rmtree(dest / ".git", ignore_errors=True)  # analysers never need history
    files = sum(1 for _ in _iter_files(dest))
    return {"repo": repo, "commit": commit, "files": files, "source": url, "ref": ref}


def _tree_hash(base: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(_iter_files(base)):
        h.update(str(f.relative_to(base)).encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def _iter_files(base: Path):
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            p = Path(dirpath) / fn
            if not p.is_symlink():
                yield p


def list_files(repo: str, pattern: str = "**/*.py", max_files: int = 2000) -> dict:
    """List files in a cloned repo matching a glob pattern (e.g. **/*.py, **/requirements*.txt, **/*)."""
    base = _repo_dir(repo)
    pat = pattern.removeprefix("**/")
    out = []
    for p in _iter_files(base):
        rel = str(p.relative_to(base)).replace("\\", "/")
        if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(p.name, pat):
            out.append(rel)
    out.sort()
    return {"repo": repo, "files": out[:max_files], "truncated": len(out) > max_files, "total": len(out)}


def read_file(repo: str, path: str, start: int = 1, end: int = 200) -> dict:
    """Read a line range from a file. `content` is numbered ("N: code"); `lines` holds the raw lines."""
    p = _file(repo, path)
    if not p.is_file():
        raise FileNotFoundError(f"{path} not found")
    if p.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("file too large")
    all_lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    start = max(1, int(start))
    end = min(len(all_lines), int(end), start + MAX_READ_LINES - 1)
    chunk = all_lines[start - 1:end]
    return {"path": path, "start": start, "end": end, "total_lines": len(all_lines),
            "content": "\n".join(f"{i}: {ln}" for i, ln in enumerate(chunk, start)), "lines": chunk}


def search_code(repo: str, query: str, regex: bool = False, glob: str = "**/*.py", max_results: int = 200) -> dict:
    """Search code for a literal string (or regex) and return file, line and text of each match."""
    base = _repo_dir(repo)
    if len(query) > 300:
        raise ValueError("query too long")
    pat = re.compile(query if regex else re.escape(query), re.IGNORECASE)
    matches = []
    for rel in list_files(repo, glob)["files"]:
        p = base / rel
        if p.stat().st_size > MAX_FILE_BYTES:
            continue
        for i, ln in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if pat.search(ln):
                matches.append({"file": rel, "line": i, "text": ln.strip()[:300]})
                if len(matches) >= max_results:
                    return {"matches": matches, "truncated": True}
    return {"matches": matches, "truncated": False}


def get_file_hash(repo: str, path: str) -> dict:
    """Return existence, sha256 and line count of a file (used for report existence checks)."""
    try:
        p = _file(repo, path)
    except (ValueError, FileNotFoundError) as exc:
        return {"path": path, "exists": False, "error": str(exc)}
    if not p.is_file():
        return {"path": path, "exists": False}
    data = p.read_bytes()
    return {"path": path, "exists": True, "sha256": hashlib.sha256(data).hexdigest(),
            "lines": len(data.decode("utf-8", errors="ignore").splitlines()), "bytes": len(data)}


def repo_path(repo: str) -> str:
    """Absolute path of a cloned repo inside the shared workspace (used by analysis-mcp)."""
    return str(_repo_dir(repo))


TOOLS = {
    "clone_repo": clone_repo,
    "list_files": list_files,
    "read_file": read_file,
    "search_code": search_code,
    "get_file_hash": get_file_hash,
}
