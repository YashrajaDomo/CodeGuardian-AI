"""MAF workflows (guide Phase 11B): Scanner -> Validator -> PR Gate.

* sequential: prepare -> scanner -> validator -> pr-gate   (WorkflowBuilder.add_chain)
* concurrent: prepare -> {security scan, quality scan} -> validator -> pr-gate   (fan-out / fan-in edges)

Executors reach the same agents as the LangGraph orchestrator through `common.a2a.call_agent` (A2A when the
*_A2A_URL variables are set, in-process otherwise); only the PR gate is a MAF Agent (see pr_gate_agent.py).
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from agent_framework import Executor, WorkflowBuilder, WorkflowContext, handler

from common.a2a import call_agent
from common.dedupe import merge_findings
from common.mcp_client import MCPToolbox
from common.models import Finding
from maf_track.pr_gate_agent import PRGateMAF

SECURITY_ANALYSERS = ["run_semgrep", "run_bandit", "run_secret_scan", "run_dependency_audit", "run_builtin_rules"]
QUALITY_ANALYSERS = ["run_linter", "run_builtin_rules"]


@dataclass
class PRRequest:
    owner: str
    repo: str
    number: int
    scan_id: str = field(default_factory=lambda: f"maf-{uuid.uuid4().hex[:10]}")


@dataclass
class ScanTask:
    scan_id: str
    pr: dict
    repo_id: str
    repo_url: str
    files: list[str]
    started: float


@dataclass
class ScanOutcome:
    task: ScanTask
    label: str
    candidates: list[dict]
    stats: dict


@dataclass
class ValidatedSet:
    task: ScanTask
    findings: list[dict]
    rejected: int
    timings: dict = field(default_factory=dict)


class PrepareExecutor(Executor):
    def __init__(self) -> None:
        super().__init__(id="prepare")

    @handler
    async def prepare(self, req: PRRequest, ctx: WorkflowContext[ScanTask]) -> None:
        tb = MCPToolbox()
        meta = await tb.call("github", "get_pr", owner=req.owner, repo=req.repo, number=req.number)
        changed = await tb.call("github", "get_pr_files", owner=req.owner, repo=req.repo, number=req.number)
        clone = await tb.call("repo", "clone_repo", url=meta["clone_url"], ref=meta.get("head_sha"))
        pr = {"owner": req.owner, "repo": req.repo, "number": req.number, "head_sha": meta.get("head_sha")}
        files = [f["filename"] for f in changed.get("files", []) if f.get("status") != "removed"]
        await ctx.send_message(ScanTask(req.scan_id, pr, clone["repo"], meta["clone_url"], files, time.time()))


class ScanExecutor(Executor):
    def __init__(self, id: str, analysers: list[str] | None = None, use_llm: bool = True) -> None:  # noqa: A002
        super().__init__(id=id)
        self.analysers, self.use_llm = analysers, use_llm

    @handler
    async def scan(self, task: ScanTask, ctx: WorkflowContext[ScanOutcome]) -> None:
        payload: dict[str, Any] = {"repo_id": task.repo_id, "files": task.files, "mode": "pr",
                                   "use_llm": self.use_llm, "group": self.id}
        if self.analysers:
            payload["analysers"] = self.analysers
        res = await call_agent("scanner", "scan_diff", payload, task.scan_id)
        await ctx.send_message(ScanOutcome(task, self.id, res.get("candidates", []), res.get("stats", {})))


class ValidateExecutor(Executor):
    def __init__(self) -> None:
        super().__init__(id="validator")

    async def _validate(self, outcomes: list[ScanOutcome], ctx: WorkflowContext[ValidatedSet]) -> None:
        task = outcomes[0].task
        merged = merge_findings([Finding.model_validate(c) for o in outcomes for c in o.candidates])
        res = await call_agent("validator", "validate_findings",
                               {"repo_id": task.repo_id, "repo_url": task.repo_url,
                                "candidates": [f.model_dump(mode="json") for f in merged]}, task.scan_id)
        await ctx.send_message(ValidatedSet(task, res.get("validated", []), len(res.get("rejected", [])),
                                            {o.label: o.stats.get("duration_s", 0) for o in outcomes}))

    @handler
    async def one(self, outcome: ScanOutcome, ctx: WorkflowContext[ValidatedSet]) -> None:
        await self._validate([outcome], ctx)

    @handler
    async def many(self, outcomes: list[ScanOutcome], ctx: WorkflowContext[ValidatedSet]) -> None:
        await self._validate(outcomes, ctx)


class PRGateExecutor(Executor):
    def __init__(self) -> None:
        super().__init__(id="pr-gate")

    @handler
    async def gate(self, vs: ValidatedSet, ctx: WorkflowContext[None, dict]) -> None:
        findings = [Finding.model_validate(f) for f in vs.findings]
        out = await PRGateMAF(vs.task.pr, vs.task.scan_id).run(findings)
        out.update({"scan_id": vs.task.scan_id, "findings": len(findings), "rejected": vs.rejected,
                    "scan_timings": vs.timings, "duration_s": round(time.time() - vs.task.started, 2)})
        await ctx.yield_output(out)


def sequential_workflow():
    prepare, scan, validate, gate = PrepareExecutor(), ScanExecutor("scanner"), ValidateExecutor(), PRGateExecutor()
    return (WorkflowBuilder(name="codeguardian-sequential", start_executor=prepare)
            .add_chain([prepare, scan, validate, gate]).build())


def concurrent_workflow():
    prepare = PrepareExecutor()
    security = ScanExecutor("security-scan", SECURITY_ANALYSERS, use_llm=True)
    quality = ScanExecutor("quality-scan", QUALITY_ANALYSERS, use_llm=False)
    validate, gate = ValidateExecutor(), PRGateExecutor()
    return (WorkflowBuilder(name="codeguardian-concurrent", start_executor=prepare)
            .add_fan_out_edges(prepare, [security, quality])
            .add_fan_in_edges([security, quality], validate)
            .add_edge(validate, gate)
            .build())


async def run_pr(owner: str, repo: str, number: int, variant: str = "sequential") -> dict:
    wf = concurrent_workflow() if variant == "concurrent" else sequential_workflow()
    result = await wf.run(PRRequest(owner, repo, number))
    outputs = result.get_outputs()
    return outputs[-1] if outputs else {"error": "workflow produced no output"}
