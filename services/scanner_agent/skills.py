"""A2A skills of the Repo Scanner Agent: scan_files, scan_diff."""
from __future__ import annotations

import time

from common.a2a import AgentSpec, SkillSpec
from common.mcp_client import MCPToolbox
from services.scanner_agent.agent import ScannerAgent


async def _scan(inp: dict, mode: str) -> dict:
    deadline = time.time() + float(inp["deadline_s"]) if inp.get("deadline_s") else None
    agent = ScannerAgent(MCPToolbox(), use_rag=inp.get("use_rag"), use_llm=inp.get("use_llm", True),
                         prompt_version=inp.get("prompt_version"), max_llm_files=inp.get("max_llm_files"),
                         analysers=inp.get("analysers"))
    res = await agent.scan(inp["repo_id"], files=inp.get("files") or None, mode=mode, deadline=deadline)
    out = res.model_dump(mode="json")
    out["group"] = inp.get("group", "all")
    return out


async def scan_files(inp: dict) -> dict:
    """Scan a repository or one file group (fan-out). Input: repo_id, files?, group?, deadline_s?, max_llm_files?."""
    return await _scan(inp, inp.get("mode", "full"))


async def scan_diff(inp: dict) -> dict:
    """Scan the files changed by a PR (plus affected neighbours). Input: repo_id, files, diff?."""
    return await _scan(inp, "pr")


SPEC = AgentSpec(
    name="scanner-agent",
    description="Repo Scanner Agent: runs static analysers through analysis-mcp, risk-ranks files and asks the "
                "LLM (grounded by RAG) to review the riskiest ones. Returns candidate findings.",
    skills={
        "scan_files": SkillSpec("scan_files", "Scan files", "Scan a repository or a group of files", scan_files,
                                ["scan", "security", "quality"]),
        "scan_diff": SkillSpec("scan_diff", "Scan PR diff", "Scan the changed files of a pull request", scan_diff,
                               ["scan", "pull-request"]),
    },
)
