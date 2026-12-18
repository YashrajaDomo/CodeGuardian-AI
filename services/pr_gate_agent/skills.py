"""A2A skills of the PR Gate Agent: decide_pr, publish_result."""
from __future__ import annotations

from common.a2a import AgentSpec, SkillSpec
from common.mcp_client import MCPToolbox
from common.models import Finding
from services.pr_gate_agent import policy
from services.pr_gate_agent.agent import publish_result as _publish


async def decide_pr(inp: dict) -> dict:
    """Input: findings[], scan_status, report_status, errors[], override? {previous, user, reason}."""
    if inp.get("override"):
        o = inp["override"]
        return policy.override(o.get("previous", {}), o["user"], o["reason"]).to_dict()
    findings = [Finding.model_validate(f) for f in inp.get("findings", [])]
    return policy.decide(findings, inp.get("scan_status", "completed"), inp.get("report_status", "approved"),
                         inp.get("errors") or []).to_dict()


async def publish_result(inp: dict) -> dict:
    """Input: pr {owner, repo, number, head_sha, check_run_id?}, decision, findings[], report_url?, scan_id."""
    findings = [Finding.model_validate(f) for f in inp.get("findings", [])]
    return await _publish(MCPToolbox(), inp["pr"], inp["decision"], findings, inp.get("report_url"),
                          inp.get("scan_id", ""))


SPEC = AgentSpec(
    name="pr-gate-agent",
    description="PR Gate Agent: applies the deterministic gate policy (section 4.4) to validated findings and "
                "publishes the check run, line annotations and review on the pull request via github-mcp.",
    skills={
        "decide_pr": SkillSpec("decide_pr", "Decide PR", "Approve, approve with warnings or block a PR", decide_pr,
                               ["gate", "policy"]),
        "publish_result": SkillSpec("publish_result", "Publish result",
                                    "Post the check run, annotations, review and comment", publish_result,
                                    ["github", "checks"]),
    },
)
