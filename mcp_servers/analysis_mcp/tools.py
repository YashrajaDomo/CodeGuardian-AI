"""analysis-mcp tools: run static analysers on a cloned repo and return normalised Finding JSON.

Repositories are never executed. Each tool runs in the sandboxed workspace with a timeout and returns
{"tool", "available", "findings": [Finding...], "error"}.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from packaging.version import InvalidVersion, Version

from common.config import get_settings
from common.models import ToolRun
from mcp_servers.analysis_mcp import rules_engine
from mcp_servers.analysis_mcp.normalisers.tools import (
    RUFF_SELECT,
    normalise_bandit,
    normalise_gitleaks,
    normalise_pip_audit,
    normalise_ruff,
    normalise_semgrep,
)
from mcp_servers.repo_mcp.tools import _repo_dir, list_files

HERE = Path(__file__).resolve().parent
SEMGREP_RULES = HERE / "rules" / "semgrep-python.yml"
ADVISORIES = HERE / "advisories.json"


TOOLS_DIRS = [HERE.parent.parent / ".tools" / "venv" / ("Scripts" if os.name == "nt" else "bin")]


def _bin(name: str) -> str | None:
    """Locate an analyser: ANALYSIS_TOOLS_PATH, the isolated .tools venv, PATH, then this interpreter's dir."""
    exe = name + (".exe" if os.name == "nt" else "")
    extra = [Path(p) for p in os.environ.get("ANALYSIS_TOOLS_PATH", "").split(os.pathsep) if p]
    for d in extra + TOOLS_DIRS:
        if (d / exe).exists():
            return str(d / exe)
    found = shutil.which(name)
    if found:
        return found
    candidate = Path(sys.executable).parent / exe
    return str(candidate) if candidate.exists() else None


def _run(cmd: list[str], cwd: Path, ok_codes: tuple[int, ...] = (0, 1)) -> tuple[int, str, str]:
    env = {**os.environ, "SEMGREP_SEND_METRICS": "off", "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"}
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="ignore",
                       timeout=get_settings().tool_timeout_seconds, env=env, check=False)
    if p.returncode not in ok_codes:
        raise RuntimeError(f"{Path(cmd[0]).name} exit {p.returncode}: {p.stderr.strip()[-400:]}")
    return p.returncode, p.stdout, p.stderr


def _result(tool: str, start: float, findings=None, available=True, error=None) -> dict:  # noqa: ANN001
    return ToolRun(tool=tool, available=available, findings=findings or [], error=error,
                   duration_s=round(time.time() - start, 2)).model_dump(mode="json")


def _filter(findings: list, paths: list[str] | None) -> list:
    if not paths:
        return findings
    wanted = {p.replace("\\", "/") for p in paths}
    return [f for f in findings if f.file_path in wanted]


def run_semgrep(repo: str, paths: list[str] | None = None) -> dict:
    """Run Semgrep with the local CodeGuardian ruleset (no registry download, metrics off)."""
    t = time.time()
    exe = _bin("semgrep")
    if not exe:
        return _result("semgrep", t, available=False, error="semgrep not installed")
    base = _repo_dir(repo)
    config = os.environ.get("SEMGREP_CONFIG", str(SEMGREP_RULES))
    try:
        _, out, _ = _run([exe, "scan", "--config", config, "--json", "--metrics=off", "--quiet", "--disable-version-check",
                          *(paths or ["."])], base)
        return _result("semgrep", t, _filter(normalise_semgrep(json.loads(out or "{}"), base), paths))
    except Exception as exc:  # tool failure is reported, scanner decides (fail closed in PR mode)
        return _result("semgrep", t, error=str(exc))


PYTHON_SUFFIXES = (".py", ".pyi")


def _python_paths(paths: list[str] | None) -> list[str] | None:
    """Python-only linters lint every explicitly passed file as Python (ruff reported `true`/`null` in
    package-lock.json as undefined names), so explicit path lists are narrowed to Python files."""
    return None if paths is None else [p for p in paths if p.lower().endswith(PYTHON_SUFFIXES)]


def run_bandit(repo: str, paths: list[str] | None = None) -> dict:
    """Run Bandit (Python security linter) and normalise its JSON output."""
    t = time.time()
    exe = _bin("bandit")
    if not exe:
        return _result("bandit", t, available=False, error="bandit not installed")
    base = _repo_dir(repo)
    paths = _python_paths(paths)
    if paths == []:
        return _result("bandit", t, [])
    try:
        targets = paths or ["."]
        _, out, _ = _run([exe, "-f", "json", "-q", "-r", *targets, "-x", "./.git,./node_modules"], base)
        return _result("bandit", t, _filter(normalise_bandit(json.loads(out or "{}"), base), paths))
    except Exception as exc:
        return _result("bandit", t, error=str(exc))


def run_linter(repo: str, paths: list[str] | None = None) -> dict:
    """Run Ruff with the bug/smell rule set (unused code, complexity, resource leaks, naming...)."""
    t = time.time()
    exe = _bin("ruff")
    if not exe:
        return _result("ruff", t, available=False, error="ruff not installed")
    base = _repo_dir(repo)
    paths = _python_paths(paths)
    if paths == []:
        return _result("ruff", t, [])
    try:
        _, out, _ = _run([exe, "check", "--isolated", "--no-cache", "--exit-zero", "--output-format", "json",
                          "--select", RUFF_SELECT, "--config", "lint.mccabe.max-complexity = 10",
                          *(paths or ["."])], base, ok_codes=(0, 1, 2))
        return _result("ruff", t, _filter(normalise_ruff(json.loads(out or "[]"), base), paths))
    except Exception as exc:
        return _result("ruff", t, error=str(exc))


def run_secret_scan(repo: str, paths: list[str] | None = None) -> dict:
    """Run Gitleaks over the working tree (no git history); secrets are masked in the evidence."""
    t = time.time()
    exe = _bin("gitleaks")
    if not exe:
        return _result("gitleaks", t, available=False, error="gitleaks not installed")
    base = _repo_dir(repo)
    with tempfile.TemporaryDirectory() as td:
        report = Path(td) / "gitleaks.json"
        try:
            try:
                _run([exe, "dir", ".", "--report-format", "json", "--report-path", str(report), "--no-banner",
                      "--exit-code", "0"], base)
            except RuntimeError:
                _run([exe, "detect", "--no-git", "--source", ".", "--report-format", "json", "--report-path",
                      str(report), "--no-banner", "--exit-code", "0"], base)
            raw = json.loads(report.read_text() or "[]") if report.exists() else []
            return _result("gitleaks", t, _filter(normalise_gitleaks(raw, base), paths))
        except Exception as exc:
            return _result("gitleaks", t, error=str(exc))


def _offline_audit(base: Path, req: str) -> list[dict]:
    db = json.loads(ADVISORIES.read_text())
    deps = []
    for ln in (base / req).read_text(encoding="utf-8", errors="ignore").splitlines():
        ln = ln.split("#")[0].strip()
        if "==" not in ln:
            continue
        name, ver = (x.strip() for x in ln.split("==", 1))
        vulns = []
        for adv in db.get(name.lower(), []):
            try:
                if Version(ver) < Version(adv["fixed"]):
                    vulns.append({"id": adv["id"], "aliases": adv.get("aliases", []), "fix_versions": [adv["fixed"]],
                                  "description": adv["summary"]})
            except InvalidVersion:
                continue
        deps.append({"name": name, "version": ver, "vulns": vulns})
    return deps


def run_dependency_audit(repo: str, paths: list[str] | None = None) -> dict:
    """Audit pinned requirements*.txt with pip-audit (OSV/PyPI); falls back to the bundled offline
    advisory list when pip-audit or the network is unavailable."""
    t = time.time()
    base = _repo_dir(repo)
    reqs = [f for f in list_files(repo, "**/requirements*.txt")["files"] if not paths or f in paths]
    exe = _bin("pip-audit")
    findings, errors = [], []
    offline = get_settings().use_mocks or not exe
    for req in reqs:
        raw = None
        if not offline:
            try:
                _, out, _ = _run([exe, "-r", req, "--no-deps", "--disable-pip", "-f", "json", "--progress-spinner",
                                  "off"], base)
                raw = json.loads(out or "{}")
                findings += normalise_pip_audit(raw, base, req, "pip-audit")
            except Exception as exc:
                errors.append(f"pip-audit failed for {req} ({exc}); used offline advisories")
        if raw is None:
            findings += normalise_pip_audit(_offline_audit(base, req), base, req, "pip-audit")
    return _result("pip-audit", t, findings, error="; ".join(errors) or None)


def run_builtin_rules(repo: str, paths: list[str] | None = None) -> dict:
    """Run CodeGuardian's built-in AST rules (vulnerabilities, bugs, errors, smells, duplicates)."""
    t = time.time()
    base = _repo_dir(repo)
    files = paths or list_files(repo, "**/*", max_files=get_settings().max_files * 5)["files"]
    files = [f for f in files if f.endswith((".py", ".env", ".ini", ".cfg", ".yaml", ".yml", ".toml", ".json"))]
    try:
        return _result("cg-rules", t, rules_engine.analyse_repo(base, files))
    except Exception as exc:
        return _result("cg-rules", t, error=str(exc))


def run_all(repo: str, paths: list[str] | None = None) -> dict:
    """Run every analyser and return their results keyed by tool."""
    runs = [fn(repo, paths) for fn in (run_semgrep, run_bandit, run_linter, run_secret_scan, run_dependency_audit,
                                         run_builtin_rules)]
    return {"runs": runs}


TOOLS = {
    "run_semgrep": run_semgrep,
    "run_bandit": run_bandit,
    "run_dependency_audit": run_dependency_audit,
    "run_secret_scan": run_secret_scan,
    "run_linter": run_linter,
    "run_builtin_rules": run_builtin_rules,
    "run_all": run_all,
}
