"""A2A skill of the Report Generator Agent: build_report (first build, or rebuild applying validator defects)."""
from __future__ import annotations

from common.a2a import AgentSpec, SkillSpec
from common.models import Defect, ScanResult, ValidationResult
from services.pipeline import build_report_step
from services.report_agent.generator import ReportGenerator


async def build_report(inp: dict) -> dict:
    """Input: scan_meta, scan_result, validation, mode  -> report JSON.
    Rebuild: report, defects[] -> corrected report (offending items fixed or dropped)."""
    if inp.get("report") is not None:
        defects = [Defect.model_validate(d) for d in inp.get("defects", [])]
        return ReportGenerator().apply_defects(inp["report"], defects)
    return build_report_step(inp["scan_meta"], ScanResult.model_validate(inp["scan_result"]),
                             ValidationResult.model_validate(inp["validation"]), inp.get("mode", "full"))


SPEC = AgentSpec(
    name="report-agent",
    description="Report Generator Agent: compiles validated findings into the report JSON (rendered as HTML, "
                "PDF and JSON), with summary, scope, findings, suppressed items, dependencies, quality and plan.",
    skills={"build_report": SkillSpec("build_report", "Build report",
                                      "Build or rebuild the scan report", build_report, ["report"])},
)
