import json
from pathlib import Path

from common.models import Finding
from mcp_servers.analysis_mcp import rules_engine
from mcp_servers.analysis_mcp import tools as analysis
from mcp_servers.analysis_mcp.normalisers.tools import (
    normalise_bandit,
    normalise_gitleaks,
    normalise_pip_audit,
    normalise_ruff,
    normalise_semgrep,
)


def _repo(tmp_path: Path) -> Path:
    (tmp_path / "app.py").write_text('import os\nKEY = "abc"\ndef f(x):\n    os.system("ls " + x)\n')
    (tmp_path / "requirements.txt").write_text("requests==2.19.1\n")
    return tmp_path


def test_bandit_normaliser(tmp_path):
    base = _repo(tmp_path)
    raw = {"results": [{"filename": "./app.py", "line_number": 4, "line_range": [4], "test_id": "B605",
                        "issue_severity": "HIGH", "issue_confidence": "HIGH", "issue_text": "shell", "issue_cwe": {"id": 78}},
                       {"filename": "./app.py", "line_number": 1, "line_range": [1], "test_id": "B404",
                        "issue_severity": "LOW", "issue_confidence": "HIGH", "issue_text": "import", "issue_cwe": {"id": 78}}]}
    out = normalise_bandit(raw, base)
    assert len(out) == 1  # B404 import-only warning is skipped
    f = out[0]
    assert f.concept == "command-injection" and f.severity.value == "critical" and f.cwe == "CWE-78"
    assert f.evidence.strip() == 'os.system("ls " + x)' and f.start_line == 4


def test_semgrep_ruff_gitleaks_pipaudit_normalisers(tmp_path):
    base = _repo(tmp_path)
    sg = normalise_semgrep({"results": [{"check_id": "rules.cg-os-system", "path": "app.py", "start": {"line": 4},
                                         "end": {"line": 4}, "extra": {"message": "os.system. bad", "severity": "ERROR",
                                                                       "metadata": {"concept": "command-injection", "cwe": ["CWE-78: x"]}}}]}, base)
    assert sg[0].cwe == "CWE-78" and sg[0].tools == ["semgrep"]
    rf = normalise_ruff([{"code": "F401", "message": "`os` imported but unused", "filename": str(base / "app.py"),
                          "location": {"row": 1, "column": 1}, "end_location": {"row": 1, "column": 10}}], base)
    assert rf[0].concept == "unused-import" and rf[0].file_path == "app.py" and rf[0].severity.value == "info"
    gl = normalise_gitleaks([{"RuleID": "generic-api-key", "File": "app.py", "StartLine": 2, "EndLine": 2,
                              "Secret": "abc", "Description": "key"}], base)
    assert gl[0].concept == "hardcoded-secret"
    pa = normalise_pip_audit({"dependencies": [{"name": "requests", "version": "2.19.1", "vulns": [
        {"id": "PYSEC-X", "aliases": ["CVE-2018-18074"], "fix_versions": ["2.20.0"], "description": "leak"}]}]},
        base, "requirements.txt")
    assert pa[0].start_line == 1 and "CVE-2018-18074" in pa[0].title and "2.20.0" in pa[0].suggested_fix


def test_rules_engine_core_rules():
    src = '''import re
import json
def q(cur, name):
    cur.execute(f"SELECT * FROM t WHERE n = '{name}'")
def r(code):
    return re.match(r"x(\\d)", code).group(1)
def s(items):
    for i in range(len(items) + 1):
        print(items[i])
def t(kind):
    if kind == 1:
        a = 1
    elif kind == 2:
        a = 2
    elif kind == 3:
        a = 3
    elif kind == 4:
        a = 4
    elif kind == 5:
        a = 5
    return a
'''
    hits, _ = rules_engine.analyse_source("m.py", src)
    rules = {h.rule for h in hits}
    assert {"CG-PY-001", "CG-PY-103", "CG-PY-101", "CG-PY-204"} <= rules
    assert "CG-PY-211" not in rules  # elif chains are not deep nesting


def test_bandit_tool_returns_valid_finding_json(seeded_repo_id):
    res = analysis.run_bandit(seeded_repo_id)
    assert res["available"] and res["error"] is None
    findings = [Finding.model_validate(f) for f in res["findings"]]
    assert any(f.concept == "sql-injection" for f in findings)
    blob = json.dumps(res)
    assert "Tr0ub4dor-prod-2024!" not in blob and "9f2c7a1e5b8d4f3a6c0e2b7d9a1f4c8e" not in blob  # secrets masked
    json.dumps(res)  # JSON serialisable (MCP transport)


def test_builtin_rules_and_dependency_audit(seeded_repo_id):
    rules = [Finding.model_validate(f) for f in analysis.run_builtin_rules(seeded_repo_id)["findings"]]
    concepts = {f.concept for f in rules}
    assert {"sql-injection", "command-injection", "insecure-deserialization", "hardcoded-secret", "off-by-one",
            "duplicate-code", "dead-code", "deep-nesting"} <= concepts
    secrets = [f for f in rules if f.concept == "hardcoded-secret"]
    assert all("Tr0ub4dor" not in f.evidence for f in secrets)  # masked
    dep = analysis.run_dependency_audit(seeded_repo_id)["findings"]
    assert dep and "CVE-2020-14343" in dep[0]["title"]


def test_missing_tool_reports_unavailable(seeded_repo_id, monkeypatch):
    monkeypatch.setattr(analysis, "_bin", lambda name: None)
    res = analysis.run_semgrep(seeded_repo_id)
    assert res["available"] is False and res["findings"] == []
