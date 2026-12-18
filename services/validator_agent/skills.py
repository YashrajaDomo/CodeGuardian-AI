"""A2A skill of the Code Validation Agent: validate_findings."""
from __future__ import annotations

from common.a2a import AgentSpec, SkillSpec
from common.config import get_settings
from common.dedupe import merge_findings
from common.mcp_client import MCPToolbox
from common.models import Finding
from services.pipeline import validate_step


async def validate_findings(inp: dict) -> dict:
    """Input: repo_id, repo_url, candidates[], baseline?. Candidates from several fan-out groups are merged first."""
    candidates = merge_findings([Finding.model_validate(f) for f in inp.get("candidates", [])])
    # Budget scales with the files to re-read (hash + ~1 read per 400 lines each), bounded via MAX_FILES upstream.
    files = {f.file_path for f in candidates}
    budget = max(get_settings().max_tool_calls, 10 * len(files) + 20)
    res = await validate_step(MCPToolbox(max_calls=budget), inp["repo_id"], inp["repo_url"], candidates,
                              baseline=bool(inp.get("baseline")))
    return res.model_dump(mode="json")


SPEC = AgentSpec(
    name="validator-agent",
    description="Code Validation Agent: re-reads the code around each candidate finding, checks evidence, "
                "reachability and mitigations, applies developer feedback and adjusts severity.",
    skills={"validate_findings": SkillSpec("validate_findings", "Validate findings",
                                           "Confirm, reject or re-grade candidate findings", validate_findings,
                                           ["validation", "false-positive-reduction"])},
)
