"""Scan pipeline steps: prepare -> scan -> validate findings -> build report -> validate report -> publish.

Phase 1 runs them as a sequential chain (`run_scan`); the LangGraph orchestrator (Phase 8) calls the same
step functions from its nodes.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any

from common.config import get_settings
from common.evidence import fingerprint
from common.llm import model_name, usage_tracker
from common.logging import correlation_id, get_logger, log
from common.mcp_client import MCPToolbox
from common.memory import get_memory, repo_key
from common.models import Finding, ReportValidationResult, ScanResult, ValidationResult, utcnow
from services.report_agent.generator import ReportGenerator
from services.scanner_agent.agent import ScannerAgent
from services.validator_agent.agent import CodeValidationAgent

logger = get_logger("pipeline")
MAX_REPORT_RETRIES = 2


def knowledge_sources() -> list[str]:
    from rag.ingest import DATA_DIR, parse_doc

    return sorted({parse_doc(p)[0].get("source", p.stem) for p in DATA_DIR.glob("*.md")})


async def prepare_repo(toolbox: MCPToolbox, repo_url: str, ref: str | None) -> dict:
    clone = await toolbox.call("repo", "clone_repo", url=repo_url, ref=ref)
    if clone.get("error"):
        raise RuntimeError(f"clone failed: {clone['error']}")
    if get_settings().use_rag:
        from rag.ingest import ensure_ingested

        ensure_ingested()
    return clone


async def scan_step(toolbox: MCPToolbox, repo_id: str, files: list[str] | None, mode: str,
                    deadline: float | None = None, **agent_kw: Any) -> ScanResult:
    return await ScannerAgent(toolbox, **agent_kw).scan(repo_id, files=files, mode=mode, deadline=deadline)


async def validate_step(toolbox: MCPToolbox, repo_id: str, repo_url: str, candidates: list[Finding],
                        baseline: bool = False) -> ValidationResult:
    if baseline:  # Phase 5 baseline: accept scanner output unvalidated
        for f in candidates:
            f.fingerprint = fingerprint(f.concept or f.rule_id or f.title, f.file_path, f.evidence)
        return ValidationResult(validated=candidates, rejected=[], suppressed=[])
    return await CodeValidationAgent(toolbox).validate(repo_id, repo_url, candidates)


def build_report_step(scan_meta: dict, result: ScanResult, validation: ValidationResult, mode: str) -> dict:
    fixed = []
    if mode == "full":
        fixed = get_memory().tag_findings(scan_meta["repo_url"], validation.validated, scan_meta["scan_id"])
    else:
        for f in validation.validated:
            f.status = "new"
    return ReportGenerator().build(scan=scan_meta, findings=validation.validated, suppressed=validation.suppressed,
                                   rejected=validation.rejected, fixed=fixed, stats=result.stats,
                                   knowledge_sources=knowledge_sources())


async def validate_report_step(toolbox: MCPToolbox, report: dict) -> ReportValidationResult:
    from services.report_validator_agent.remote import validate_report_remote_or_local

    return await validate_report_remote_or_local(toolbox, report)


def publish_step(report: dict, validation_result: ReportValidationResult, status: str = "completed") -> dict:
    """Store reports (Blob/local), record the run, findings history and semantic memory."""
    gen = ReportGenerator()
    gen.attach_validation(report, validation_result)
    scan = report["scan"]
    sid = scan["scan_id"]
    from common.storage import get_storage

    storage = get_storage()
    urls = {
        "json": storage.save(f"{sid}.json", json.dumps(report, indent=2).encode(), "application/json"),
        "html": storage.save(f"{sid}.html", gen.render_html(report).encode(), "text/html; charset=utf-8"),
        "pdf": storage.save(f"{sid}.pdf", gen.render_pdf(report), "application/pdf"),
    }
    mem = get_memory()
    findings = [Finding.model_validate(f) for f in report["findings"]]
    if status == "completed":
        mem.save_findings(scan["repo_url"], sid, findings)
        if scan.get("mode") == "full" and report.get("fixed"):
            mem.mark_fixed(scan["repo_url"], {f.get("fingerprint") for f in report["fixed"] if f.get("fingerprint")})
        _semantic_memory(scan["repo_url"], findings)
    mem.update_run(sid, scan["repo_url"], **{"ref": scan.get("ref"), "mode": scan.get("mode"),
                    "status": status, "commit": scan.get("commit"), "summary": report["summary"],
                    "fingerprints": [f.fingerprint for f in findings if f.fingerprint], "urls": urls,
                    "gate": scan.get("gate"), "duration_s": report["scope"].get("duration_s"),
                    "tokens": scan.get("tokens"), "validation": validation_result.status,
                    "rejected": report.get("rejected_count", 0), "finished_at": utcnow(),
                    "pr": scan.get("pr"), "top_files": [t["file"] for t in report.get("top_risky_files", [])[:5]],
                    "llm_judgement": [w.model_dump() for w in validation_result.warnings]})
    return urls


def _semantic_memory(repo_url: str, findings: list[Finding]) -> None:
    try:
        from rag.store import get_store

        store = get_store(get_settings().search_memory_index)
        store.upsert([{"id": f.fingerprint, "content": f"{f.title}. {f.explanation[:300]} Evidence: {f.evidence}",
                       "source": "findings-memory", "title": f.title, "topic": "finding", "language": "python",
                       "cwe_id": f.cwe or "", "repo": repo_key(repo_url), "fingerprint": f.fingerprint,
                       "concept": f.concept or ""} for f in findings if f.fingerprint])
    except Exception as exc:  # semantic memory is best-effort
        log(logger, "semantic memory upsert failed", error=str(exc))


async def run_scan(repo_url: str, ref: str | None = None, mode: str = "full", files: list[str] | None = None,
                   baseline: bool = False, scan_id: str | None = None, save: bool = True,
                   scanner_kw: dict | None = None) -> dict:
    """Sequential agent chain used by the CLI and tests (Phase 1)."""
    s = get_settings()
    scan_id = scan_id or f"scan-{uuid.uuid4().hex[:12]}"
    correlation_id.set(scan_id)
    t0 = time.time()
    tokens0 = usage_tracker.snapshot()
    from common.llm import new_usage_scope

    new_usage_scope(get_settings().max_tokens_per_scan or None)  # per-scan token budget (direct pipeline)
    toolbox = MCPToolbox()
    clone = await prepare_repo(toolbox, repo_url, ref)
    result = await scan_step(toolbox, clone["repo"], files, mode, **(scanner_kw or {}))
    validation = await validate_step(toolbox, clone["repo"], repo_url, result.candidates, baseline=baseline)
    meta = {"scan_id": scan_id, "repo_url": repo_url, "repo_id": clone["repo"], "ref": ref, "commit": clone["commit"],
            "mode": mode, "scanned_at": utcnow(), "model": model_name(), "prompt_version": s.prompt_version,
            "rag": s.use_rag, "baseline": baseline, "errors": result.errors}
    report = build_report_step(meta, result, validation, mode)
    gen = ReportGenerator()
    status, vres = "completed", None
    for attempt in range(MAX_REPORT_RETRIES + 1):
        vres = await validate_report_step(toolbox, report)
        if vres.status == "approved":
            break
        if attempt == MAX_REPORT_RETRIES:
            status = "failed"  # fail closed
            break
        report = gen.apply_defects(report, vres.defects)
    if result.stats.partial and mode == "pr":
        status = "failed"
    tokens1 = usage_tracker.snapshot()
    report["scan"]["tokens"] = {k: tokens1[k] - tokens0[k] for k in tokens1}
    report["scope"]["duration_s"] = round(time.time() - t0, 2)
    urls = publish_step(report, vres, status) if save else {}
    log(logger, "scan finished", status=status, findings=report["summary"]["total"])
    return {"scan_id": scan_id, "status": status, "report": report, "urls": urls, "validation": vres}
