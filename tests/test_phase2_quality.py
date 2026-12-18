"""Precision safeguards found on Azure (gpt-5-nano): LLM issues are classified and merged with static findings,
proven-safe findings are rejected deterministically; plus the MAF track and the Foundry definition."""
from __future__ import annotations

from common.models import Category, Finding, Severity
from common.severity import infer_concept
from services.scanner_agent.agent import absorb_llm_duplicates


def _f(fid, line, cat="vulnerability", concept=None, tools=("cg-rules",), path="app/db/users.py", title="t"):
    return Finding(id=fid, category=Category(cat), severity=Severity.MAJOR, title=title, file_path=path,
                   start_line=line, end_line=line, evidence="x", explanation="e", suggested_fix="f", confidence=0.8,
                   tools=list(tools), concept=concept)


def test_infer_concept_from_llm_titles():
    assert infer_concept("SQL query built with string formatting in find_user") == "sql-injection"
    assert infer_concept("Hard-coded JWT signing secret", cwe=None) == "hardcoded-secret"
    assert infer_concept("Off-by-one loop bound in total_quantity") == "off-by-one"
    assert infer_concept("Resource opened without being closed in export_orders") == "resource-leak"
    assert infer_concept("Mutable default argument in add_item") == "mutable-default"
    assert infer_concept("anything", cwe="CWE-502") == "insecure-deserialization"
    assert infer_concept("Nice variable names") is None


def test_llm_duplicate_absorbed_into_static_finding():
    static = [_f("s1", 14, concept="sql-injection")]
    llm = [_f("l1", 13, concept="sql-injection", tools=("llm-review",)),  # one line off: same issue
           _f("l2", 40, concept="sql-injection", tools=("llm-review",))]  # elsewhere: a new issue
    out = absorb_llm_duplicates(static, llm)
    assert [f.id for f in out] == ["s1", "l2"] and "llm-review" in out[0].tools


async def test_validator_rejects_proven_safe_without_llm(seeded_repo_id):
    from common.mcp_client import MCPToolbox
    from services.validator_agent.agent import CodeValidationAgent

    class Boom:  # the LLM must not even be consulted for proven-safe findings
        def with_structured_output(self, *a, **k):
            raise AssertionError("LLM called")

    decoys = [
        Finding(id="d1", category=Category.VULNERABILITY, severity=Severity.CRITICAL, title="Hard-coded credential",
                file_path="tests/test_users.py", start_line=4, end_line=4, evidence='TEST_PASSWORD = "fixture-password-123"',
                explanation="e", suggested_fix="f", confidence=0.9, tools=["llm-review"], concept="hardcoded-secret",
                cwe="CWE-798"),
        Finding(id="d2", category=Category.VULNERABILITY, severity=Severity.MAJOR, title="Weak hash",
                file_path="app/utils/serialization.py", start_line=15, end_line=15,
                evidence="return hashlib.md5(payload.encode(), usedforsecurity=False).hexdigest()",
                explanation="e", suggested_fix="f", confidence=0.9, tools=["semgrep"], concept="weak-hash", cwe="CWE-327"),
    ]
    res = await CodeValidationAgent(MCPToolbox(), llm=Boom()).validate(seeded_repo_id, "local:seeded_repo", decoys)
    assert not res.validated and len(res.rejected) == 2
    assert all(r.reason.startswith("deterministic:") for r in res.rejected)


async def test_maf_sequential_and_concurrent_workflows(fresh_memory):
    from maf_track.workflows import run_pr

    blocked = await run_pr("demo", "maf", 1, "sequential")
    assert blocked["decision"]["decision"] == "block" and blocked["gate_result"]["decision"] == "block"
    clean = await run_pr("demo", "maf", 2, "concurrent")
    assert clean["decision"]["decision"] == "approve"
    assert set(clean["scan_timings"]) == {"security-scan", "quality-scan"}  # fan-out / fan-in


def test_foundry_agent_definition_and_fallback():
    import asyncio

    from common.mcp_client import MCPToolbox
    from services.report_validator_agent.foundry import OUTPUT_SCHEMA, agent_definition, configured
    from services.report_validator_agent.remote import validate_report_remote_or_local

    d = agent_definition("https://example.org/mcp").as_dict()
    assert d["kind"] == "prompt" and d["tools"][0]["type"] == "mcp" and d["text"]["format"]["schema"] == OUTPUT_SCHEMA
    assert not configured()
    report = {"scan": {"repo_id": "missing"}, "findings": [], "summary": {"total": 0, "by_severity": {}},
              "scope": {"knowledge_sources": []}}
    res = asyncio.run(validate_report_remote_or_local(MCPToolbox(), report))
    assert res.validator.startswith("local")


async def test_validator_reads_each_file_once_under_concurrency(seeded_repo_id):
    """Regression: concurrent validation re-read the same file per finding and hit the 400 tool-call budget."""
    from common.mcp_client import MCPToolbox
    from services.validator_agent.agent import CodeValidationAgent

    findings = [_f(f"f{i}", 10 + (i % 5), concept="sql-injection", path="app/db/users.py") for i in range(60)]
    tb = MCPToolbox(max_calls=1000)
    await CodeValidationAgent(tb, use_memory=False).validate(seeded_repo_id, "local:seeded_repo", findings)
    assert tb.calls <= 3, f"{tb.calls} tool calls for one file"


def test_python_linters_ignore_non_python_files(tmp_path, monkeypatch):
    """Regression (real repos): ruff linted package-lock.json as Python -> 'Undefined name `true`' findings."""
    from mcp_servers.analysis_mcp import tools as an

    assert an._python_paths(["a.py", "package-lock.json", "b.pyi", "README.md"]) == ["a.py", "b.pyi"]
    assert an._python_paths(None) is None
    monkeypatch.setattr(an, "_repo_dir", lambda repo: tmp_path)
    (tmp_path / "package-lock.json").write_text('{\n  "optional": true,\n  "page": null\n}\n')
    for run in (an.run_linter, an.run_bandit):
        res = run("any", ["package-lock.json"])
        assert res["findings"] == [], res


async def test_equal_snippets_on_different_lines_are_not_duplicates():
    """Regression: the duplicate check used line-independent fingerprints, so a rebuild could never fix it and
    every real-repo scan with repeated lines failed after 2 rebuilds."""
    from services.report_agent.generator import ReportGenerator
    from services.report_validator_agent.agent import ReportValidationAgent

    lines = [f"line {i}" for i in range(1, 13)]
    lines[2] = lines[8] = "x"  # identical snippet on lines 3 and 9

    class FakeRepo:  # repo-mcp stand-in
        calls = 0

        async def call(self, server, tool, **kw):  # noqa: ANN001, ANN003
            return {"exists": True, "lines": len(lines)} if tool == "get_file_hash" else \
                {"lines": lines[kw["start"] - 1:kw["end"]]}

    a = _f("a", 3, cat="bug", concept="mutable-default", path="app/x.py")
    b = _f("b", 9, cat="bug", concept="mutable-default", path="app/x.py")
    rep = ReportGenerator().build(scan={"repo": "r", "repo_id": "none", "scan_id": "s"}, findings=[a, b])
    assert rep["findings"][0]["fingerprint"] == rep["findings"][1]["fingerprint"]
    defects, _ = await ReportValidationAgent(FakeRepo(), use_llm=False)._mechanical(rep, "none")
    assert not [d for d in defects if d.code == "duplicate"], defects

    same_line = dict(rep["findings"][1], start_line=3, end_line=3, id="CG-0003")
    defects, _ = await ReportValidationAgent(FakeRepo(), use_llm=False)._mechanical(
        dict(rep, findings=rep["findings"] + [same_line]), "none")
    dups = [d for d in defects if d.code == "duplicate"]
    assert [d.finding_id for d in dups] == ["CG-0003"]
    fixed = ReportGenerator().apply_defects(dict(rep, findings=rep["findings"] + [same_line]), dups)
    assert len(fixed["findings"]) == 2  # the rebuild drops the real duplicate, so the loop converges
