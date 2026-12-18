"""Selects the Report Validation Agent implementation (guide Phase 11A).

Mechanical checks always run locally (deterministic guarantees never depend on a remote model). The
judgement part comes from the Foundry-hosted `report-validator` agent when FOUNDRY_PROJECT_ENDPOINT and
FOUNDRY_AGENT_ID are configured; if Foundry is unreachable the local LLM judgement is used and the
fallback is recorded as a check.
"""
from __future__ import annotations

from common.logging import get_logger, log
from common.mcp_client import MCPToolbox
from common.models import CheckRecord, ReportValidationResult
from services.report_validator_agent import foundry
from services.report_validator_agent.agent import ReportValidationAgent

logger = get_logger("report-validator.remote")
# Codes the Foundry agent may raise that the local mechanical checks already decide deterministically
MECHANICAL = {"path_not_found", "line_out_of_range", "evidence_mismatch", "missing_field", "inconsistent_severity",
              "bad_cwe", "bad_owasp", "duplicate", "unknown_citation", "unmasked_secret"}


async def validate_report_remote_or_local(toolbox: MCPToolbox, report: dict) -> ReportValidationResult:
    if not foundry.configured():
        return await ReportValidationAgent(toolbox).validate(report)
    local = ReportValidationAgent(toolbox, use_llm=False)
    result = await local.validate(report)
    result.checks = [c for c in result.checks if c.name != "llm_judgement"]
    try:
        issues, status = await foundry.foundry_judgement(report)
        # Foundry findings are advisory: mechanical codes are cross-checked locally, so they become warnings
        result.warnings += issues
        disagree = status == "defects" and result.status == "approved"
        result.checks.append(CheckRecord(
            name="foundry_agent_judgement", passed=not issues,
            details=(f"Foundry agent {foundry.get_settings().foundry_agent_id}: {status}, {len(issues)} issue(s)"
                     + ("; local mechanical checks passed, so issues are advisory" if disagree else ""))))
        result.validator = f"foundry:{foundry.get_settings().foundry_agent_id}+local-mechanical"
    except Exception as exc:
        log(logger, "foundry agent unavailable, using local judgement", error=str(exc)[:300])
        warnings = await ReportValidationAgent(toolbox)._judgement(report)
        result.warnings += warnings
        result.checks.append(CheckRecord(name="foundry_agent_judgement", passed=False,
                                         details=f"Foundry unavailable ({type(exc).__name__}); local LLM judgement used"))
        result.checks.append(CheckRecord(name="llm_judgement", passed=not [w for w in warnings if w.code == "judgement"],
                                         details=f"{len(warnings)} warning(s)"))
        result.validator = "local-report-validator (foundry fallback)"
    return result


__all__ = ["MECHANICAL", "validate_report_remote_or_local"]
