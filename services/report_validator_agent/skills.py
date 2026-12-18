"""A2A skill of the Report Validation Agent: validate_report (Foundry-hosted agent when configured)."""
from __future__ import annotations

from common.a2a import AgentSpec, SkillSpec
from common.mcp_client import MCPToolbox
from services.report_validator_agent.remote import validate_report_remote_or_local


async def validate_report(inp: dict) -> dict:
    """Input: report -> ReportValidationResult (approved | defects, checks, warnings)."""
    res = await validate_report_remote_or_local(MCPToolbox(), inp["report"])
    return res.model_dump(mode="json")


SPEC = AgentSpec(
    name="report-validator-agent",
    description="Report Validation Agent: checks the report for completeness, evidence, consistency and "
                "hallucinated paths, lines, CWEs or citations before it is published.",
    skills={"validate_report": SkillSpec("validate_report", "Validate report",
                                         "Approve a report or return defects", validate_report,
                                         ["validation", "report"])},
)
