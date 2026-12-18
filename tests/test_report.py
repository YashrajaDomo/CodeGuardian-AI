"""Report Generator + Report Validation Agent (Phase 6B checkpoint)."""
import copy

from common.mcp_client import MCPToolbox
from services.pipeline import knowledge_sources
from services.report_agent.generator import ReportGenerator
from services.report_validator_agent.agent import ReportValidationAgent
from services.scanner_agent.agent import ScannerAgent
from services.validator_agent.agent import CodeValidationAgent


async def _good_report(repo_id: str) -> dict:
    tb = MCPToolbox()
    scan = await ScannerAgent(tb).scan(repo_id)
    val = await CodeValidationAgent(tb, use_memory=False).validate(repo_id, "local:seeded_repo", scan.candidates)
    return ReportGenerator().build(scan={"scan_id": "t", "repo_url": "local:seeded_repo", "repo_id": repo_id,
                                         "mode": "full", "commit": "x", "model": "heuristic-mock"},
                                   findings=val.validated, rejected=val.rejected, stats=scan.stats,
                                   knowledge_sources=knowledge_sources())


async def test_report_structure_and_renderers(seeded_repo_id):
    r = await _good_report(seeded_repo_id)
    s = r["summary"]
    assert s["total"] == len(r["findings"]) == sum(s["by_severity"].values()) == sum(s["by_category"].values())
    assert [f["id"] for f in r["findings"]][:2] == ["CG-0001", "CG-0002"]
    assert r["findings"][0]["severity"] == "critical"
    assert r["secrets"] and all("***" in f["evidence"] for f in r["findings"] if f["concept"] == "hardcoded-secret")
    assert len(r["top_risky_files"]) <= 5 and r["dependencies"]
    gen = ReportGenerator()
    html = gen.render_html(r)
    assert "CodeGuardian AI report" in html and "data-theme" in html and "CG-0001" in html
    assert gen.render_pdf(r)[:4] == b"%PDF"


async def test_report_validator_approves_good_and_catches_corrupted(seeded_repo_id):
    good = await _good_report(seeded_repo_id)
    agent = ReportValidationAgent(MCPToolbox())
    ok = await agent.validate(good)
    assert ok.status == "approved", [d.message for d in ok.defects]
    assert all(c.passed for c in ok.checks if c.name != "llm_judgement")

    bad = copy.deepcopy(good)
    bad["findings"][0]["file_path"] = "app/ghost.py"  # fake file path
    bad["summary"]["by_severity"]["critical"] += 3  # wrong count
    bad["findings"][1]["cwe"] = "CWE-99999"  # hallucinated reference
    bad["findings"][2]["end_line"] = 9999  # line out of range
    res = await agent.validate(bad)
    codes = {d.code for d in res.defects}
    assert res.status == "defects"
    assert {"path_not_found", "count_mismatch", "bad_cwe", "line_out_of_range"} <= codes

    fixed = ReportGenerator().apply_defects(bad, res.defects)
    again = await agent.validate(fixed)
    assert again.status == "approved", [d.message for d in again.defects]
    assert fixed["removed_by_validation"]
