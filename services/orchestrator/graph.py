"""LangGraph workflow (guide Phase 8, design section 4.8).

prepare_repo -> scan (fan-out over file groups, merged by reducers) -> validate_findings -> build_report
-> validate_report -> [approved] decide_pr (PR mode) -> publish -> [blocked PR] human_review (interrupt)
                     [defects, rebuilds left] build_report
                     [defects, no rebuilds left / any fatal error / time budget exceeded] fail (fail closed)

Every agent is reached through `common.a2a.call_agent` (A2A when *_A2A_URL is set, in-process otherwise).
The graph is compiled with a durable checkpointer (thread = scan id) so a blocked PR can pause at
human_review and be resumed later with a reviewer decision, even after a restart.
"""
from __future__ import annotations

import asyncio
import math
import operator
import time
from collections import defaultdict
from functools import wraps
from typing import Annotated, Any, TypedDict

from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

from common.a2a import call_agent
from common.config import get_settings
from common.logging import get_logger, log
from common.mcp_client import MCPToolbox
from common.memory import get_memory
from common.models import ReportValidationResult, ScanStats, utcnow
from services.orchestrator.events import bus

logger = get_logger("orchestrator.graph")
MAX_REPORT_REBUILDS = 2
NO_DEADLINE_NODES = {"fail", "publish", "human_review", "decide_pr"}


class ScanState(TypedDict, total=False):
    # request
    scan_id: str
    repo: str
    ref: str | None
    mode: str  # full | pr
    options: dict
    pr: dict | None
    started: float
    deadline: float
    # repository
    repo_id: str
    commit: str
    file_inventory: list[str]
    file_groups: list[dict]
    group: dict  # set only inside a fan-out branch (Send payload)
    n_groups: int
    # findings
    candidate_findings: Annotated[list, operator.add]
    scan_results: Annotated[list, operator.add]
    validation: dict
    validated_findings: list
    # report
    report_draft: dict
    report_validation: dict
    report_status: str
    retry_count: int
    # outcome
    decision: dict
    gate_result: dict
    urls: dict
    status: str
    errors: Annotated[list, operator.add]


# --------------------------------------------------------------------------- helpers
def _summary(state: dict, out: dict, name: str) -> dict:
    if name == "prepare_repo":
        return {"files": len(out.get("file_inventory", [])), "groups": [g["name"] for g in out.get("file_groups", [])]}
    if name == "scan":
        return {"group": state.get("group", {}).get("name"), "candidates": len(out.get("candidate_findings", []))}
    if name == "validate_findings":
        v = out.get("validation", {})
        return {"validated": len(v.get("validated", [])), "rejected": len(v.get("rejected", [])),
                "suppressed": len(v.get("suppressed", []))}
    if name == "build_report":
        return {"findings": len(out.get("report_draft", {}).get("findings", [])), "attempt": state.get("retry_count", 0)}
    if name == "validate_report":
        return {"status": out.get("report_status"), "defects": len(out.get("report_validation", {}).get("defects", []))}
    if name == "decide_pr":
        return {"decision": out.get("decision", {}).get("decision")}
    if name == "publish":
        return {"status": out.get("status")}
    return {}


def node(name: str):
    """Wrap a node: SSE events, global time budget, errors captured into state (fail-closed routing)."""
    def deco(fn):
        @wraps(fn)
        async def wrapped(state: ScanState) -> dict:
            sid = state["scan_id"]
            grp = state.get("group", {}).get("name") if name == "scan" else None
            bus.emit(sid, "node_started", node=name, group=grp)
            t0 = time.time()
            if name not in NO_DEADLINE_NODES and time.time() > state.get("deadline", math.inf):
                err = f"{name}: global time budget of {get_settings().scan_timeout_seconds}s exceeded"
                bus.emit(sid, "node_failed", node=name, group=grp, error=err, duration_s=0)
                return {"errors": [err]}
            try:
                from common.telemetry import span

                with span(f"node.{name}", scan_id=sid, node=name, group=grp, mode=state.get("mode")):
                    out = await fn(state) or {}
            except GraphBubbleUp:  # interrupt(): pause for the human decision
                bus.emit(sid, "node_paused", node=name, duration_s=round(time.time() - t0, 2))
                raise
            except Exception as exc:
                err = f"{name}: {type(exc).__name__}: {exc}"[:500]
                log(logger, "node failed", node=name, error=err)
                bus.emit(sid, "node_failed", node=name, group=grp, error=err, duration_s=round(time.time() - t0, 2))
                return {"errors": [err]}
            bus.emit(sid, "node_completed", node=name, group=grp, duration_s=round(time.time() - t0, 2),
                     summary=_summary(state, out, name))
            return out
        return wrapped
    return deco


def make_groups(files: list[str], max_groups: int) -> list[dict]:
    """Split the inventory by directory (two levels) and pack into at most max_groups balanced groups."""
    by_dir: dict[str, list[str]] = defaultdict(list)
    for f in files:
        parts = f.split("/")
        by_dir["/".join(parts[:2]) if len(parts) > 2 else (parts[0] if len(parts) > 1 else "(root)")].append(f)
    bins: list[dict] = []
    for d, fs in sorted(by_dir.items(), key=lambda kv: -len(kv[1])):
        if len(bins) < max_groups:
            bins.append({"dirs": [d], "files": list(fs)})
        else:
            smallest = min(bins, key=lambda b: len(b["files"]))
            smallest["dirs"].append(d)
            smallest["files"].extend(fs)
    return [{"name": "+".join(sorted(b["dirs"])), "files": sorted(b["files"])} for b in bins]


def merge_stats(results: list[dict], total: int) -> ScanStats:
    st = ScanStats(files_total=total)
    rank = {"ok": 0, "unavailable": 1, "error": 2}
    for r in results:
        s = ScanStats.model_validate(r.get("stats", {}))
        st.files_scanned += s.files_scanned
        st.files_skipped += s.files_skipped
        st.llm_files += s.llm_files
        st.tool_calls += s.tool_calls
        st.llm_calls += s.llm_calls
        st.hallucinations_dropped += s.hallucinations_dropped
        st.injection_markers += [m for m in s.injection_markers if m not in st.injection_markers]
        st.partial = st.partial or s.partial
        st.duration_s = max(st.duration_s, s.duration_s)
        for tool, status in s.tools.items():
            if rank.get(status, 0) >= rank.get(st.tools.get(tool, "ok"), 0):
                st.tools[tool] = status
    return st


def _usage(state: ScanState) -> dict:
    tot = {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    for ev in bus.all(state["scan_id"]):
        if ev["type"] == "a2a" and ev.get("status") == "completed":
            for k in tot:
                tot[k] += int((ev.get("usage") or {}).get(k, 0))
    return tot


def _break_report(report: dict) -> dict:
    """Chaos hook for the Phase 8 checkpoint: inject a hallucinated finding every time the report is built."""
    bogus = dict(report["findings"][0]) if report.get("findings") else {}
    bogus.update({"id": "CHAOS-1", "file_path": "does/not/exist.py", "start_line": 9999, "end_line": 9999,
                  "title": "Injected hallucination", "category": "vulnerability", "severity": "critical",
                  "evidence": "nothing", "explanation": "chaos", "suggested_fix": "none", "confidence": 0.9,
                  "tool": "chaos"})
    report["findings"] = [*report.get("findings", []), bogus]
    return report


# --------------------------------------------------------------------------- nodes
@node("prepare_repo")
async def prepare_repo(state: ScanState) -> dict:
    s = get_settings()
    tb = MCPToolbox()
    out: dict[str, Any] = {}
    files: list[str] | None = None
    if state.get("mode") == "pr":
        pr = dict(state["pr"])
        meta = await tb.call("github", "get_pr", owner=pr["owner"], repo=pr["repo"], number=pr["number"])
        if meta.get("error"):
            raise RuntimeError(f"get_pr failed: {meta['error']}")
        pr.update({k: meta.get(k) for k in ("head_sha", "title", "html_url", "author", "base_ref", "head_ref")
                   if meta.get(k)})
        if not pr.get("check_run_id"):
            chk = await tb.call("github", "create_check_run", owner=pr["owner"], repo=pr["repo"],
                                head_sha=pr["head_sha"], status="in_progress",
                                details_url=f"{s.ui_base_url}/scans/{state['scan_id']}")
            pr["check_run_id"] = chk.get("id")
        changed = await tb.call("github", "get_pr_files", owner=pr["owner"], repo=pr["repo"], number=pr["number"])
        files = [f["filename"] for f in changed.get("files", []) if f.get("status") != "removed"]
        out["pr"] = pr
        clone_url, ref = meta.get("clone_url") or state["repo"], pr.get("head_sha")
    else:
        clone_url, ref = state["repo"], state.get("ref")
    clone = await tb.call("repo", "clone_repo", url=clone_url, ref=ref)
    if clone.get("error"):
        raise RuntimeError(f"clone failed: {clone['error']}")
    if s.use_rag and state.get("options", {}).get("use_rag", True):
        from rag.ingest import ensure_ingested

        await asyncio.to_thread(ensure_ingested)
    listing = await tb.call("repo", "list_files", repo=clone["repo"], pattern="**/*", max_files=20000)
    inventory = listing.get("files", [])
    if files is not None:  # PR: changed files + neighbours that import a changed module
        neighbours: set[str] = set()
        for f in files:
            if f.endswith(".py"):
                mod = f.rsplit("/", 1)[-1].removesuffix(".py")
                if mod != "__init__":
                    hits = await tb.call("repo", "search_code", repo=clone["repo"],
                                         query=rf"(from|import)\s+[\w.]*\b{mod}\b", regex=True, max_results=50)
                    neighbours |= {m["file"] for m in hits.get("matches", [])}
        scope = sorted(set(files) | (neighbours & set(inventory)))
        groups = [{"name": "pr-diff", "files": scope}]
    else:
        scope = inventory
        groups = make_groups(scope, max(1, int(state.get("options", {}).get("groups") or s.scan_parallel_groups)))
    out.update({"repo_id": clone["repo"], "commit": clone.get("commit", ""), "file_inventory": scope,
                "file_groups": groups})
    return out


@node("scan")
async def scan(state: ScanState) -> dict:
    g = state["group"]
    opts = state.get("options", {})
    s = get_settings()
    n = max(1, state.get("n_groups", 1))
    payload = {"repo_id": state["repo_id"], "files": g["files"], "group": g["name"], "mode": state["mode"],
               "deadline_s": max(5.0, state["deadline"] - time.time()),
               "max_llm_files": max(1, math.ceil(s.max_llm_files / n)) if n > 1 else s.max_llm_files,
               "use_rag": opts.get("use_rag"), "prompt_version": opts.get("prompt_version"),
               "use_llm": opts.get("use_llm", True)}
    skill = "scan_diff" if state["mode"] == "pr" else "scan_files"
    res = await call_agent("scanner", skill, payload, state["scan_id"])
    return {"candidate_findings": res.get("candidates", []),
            "scan_results": [{"group": g["name"], "stats": res.get("stats", {}), "errors": res.get("errors", [])}]}


@node("validate_findings")
async def validate_findings(state: ScanState) -> dict:
    res = await call_agent("validator", "validate_findings",
                           {"repo_id": state["repo_id"], "repo_url": state["repo"],
                            "candidates": state.get("candidate_findings", []),
                            "baseline": state.get("options", {}).get("baseline", False)}, state["scan_id"])
    res.pop("_usage", None)
    return {"validation": res, "validated_findings": res.get("validated", [])}


@node("build_report")
async def build_report(state: ScanState) -> dict:
    s = get_settings()
    opts = state.get("options", {})
    if state.get("report_draft") and state.get("report_validation"):  # rebuild with the validator's defects
        report = await call_agent("report", "build_report",
                                  {"report": state["report_draft"],
                                   "defects": state["report_validation"].get("defects", [])}, state["scan_id"])
    else:
        from common.llm import model_name

        stats = merge_stats(state.get("scan_results", []), len(state.get("file_inventory", [])))
        errors = [e for r in state.get("scan_results", []) for e in r.get("errors", [])]
        meta = {"scan_id": state["scan_id"], "repo_url": state["repo"], "repo_id": state["repo_id"],
                "ref": state.get("ref") or (state.get("pr") or {}).get("head_ref"), "commit": state.get("commit"),
                "mode": state["mode"], "scanned_at": utcnow(), "model": model_name(),
                "prompt_version": opts.get("prompt_version") or s.prompt_version,
                "rag": bool(s.use_rag and opts.get("use_rag", True)), "baseline": bool(opts.get("baseline")),
                "errors": errors, "pr": state.get("pr"),
                "groups": [g["name"] for g in state.get("file_groups", [])]}
        scan_result = {"candidates": state.get("candidate_findings", []), "stats": stats.model_dump(mode="json"),
                       "errors": errors}
        report = await call_agent("report", "build_report",
                                  {"scan_meta": meta, "scan_result": scan_result, "validation": state["validation"],
                                   "mode": state["mode"]}, state["scan_id"])
    report.pop("_usage", None)
    if opts.get("break_report"):
        report = _break_report(report)
    return {"report_draft": report}


@node("validate_report")
async def validate_report(state: ScanState) -> dict:
    res = await call_agent("report-validator", "validate_report", {"report": state["report_draft"]}, state["scan_id"])
    res.pop("_usage", None)
    status = res.get("status", "defects")
    out: dict[str, Any] = {"report_validation": res, "report_status": status}
    if status != "approved":
        out["retry_count"] = state.get("retry_count", 0) + 1
    return out


@node("decide_pr")
async def decide_pr(state: ScanState) -> dict:
    stats = merge_stats(state.get("scan_results", []), 0)
    findings = state["report_draft"].get("findings", [])
    res = await call_agent("pr-gate", "decide_pr",
                           {"findings": findings, "scan_status": "partial" if stats.partial else "completed",
                            "report_status": state.get("report_status", "defects"),
                            "errors": ["scan incomplete (time or tool budget)"] if stats.partial else []},
                           state["scan_id"])
    res.pop("_usage", None)
    bus.emit(state["scan_id"], "decision", **res)
    return {"decision": res}


def _report_url(scan_id: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/reports/{scan_id}.html"


async def _publish_pr(state: ScanState, decision: dict, findings: list) -> dict:
    res = await call_agent("pr-gate", "publish_result",
                           {"pr": state["pr"], "decision": decision, "findings": findings,
                            "report_url": _report_url(state["scan_id"]), "scan_id": state["scan_id"]},
                           state["scan_id"])
    res.pop("_usage", None)
    return res


@node("publish")
async def publish(state: ScanState) -> dict:
    from services.pipeline import publish_step

    report = state["report_draft"]
    report["scan"]["tokens"] = _usage(state)
    report["scan"]["gate"] = state.get("decision")
    report["scope"]["duration_s"] = round(time.time() - state["started"], 2)
    vres = ReportValidationResult.model_validate(state["report_validation"])
    urls = await asyncio.to_thread(publish_step, report, vres, "completed")
    out: dict[str, Any] = {"urls": urls, "status": "completed"}
    if state.get("mode") == "pr":
        out["gate_result"] = await _publish_pr(state, state["decision"], report.get("findings", []))
    return out


@node("fail")
async def fail(state: ScanState) -> dict:
    """Fail closed: record the failure, keep whatever report exists, and block the PR."""
    errors = list(state.get("errors", []))
    if state.get("report_status") and state.get("report_status") != "approved":
        errors.append(f"report validation failed after {MAX_REPORT_REBUILDS} rebuild(s)")
    sid, mem = state["scan_id"], get_memory()
    out: dict[str, Any] = {"status": "failed"}
    urls: dict = {}
    if state.get("report_draft"):
        from services.pipeline import publish_step

        report = state["report_draft"]
        report["scan"]["tokens"] = _usage(state)
        report["scope"]["duration_s"] = round(time.time() - state["started"], 2)
        report["scan"]["errors"] = list(dict.fromkeys([*report["scan"].get("errors", []), *errors]))
        vres = ReportValidationResult.model_validate(state.get("report_validation") or {"status": "defects"})
        try:
            urls = await asyncio.to_thread(publish_step, report, vres, "failed")
        except Exception as exc:  # keep failing closed even if storage is down
            errors.append(f"publish: {exc}")
    mem.update_run(sid, state["repo"], status="failed", errors=errors, mode=state.get("mode"), urls=urls,
                   finished_at=utcnow(), pr=state.get("pr"))
    out["urls"] = urls
    if state.get("mode") == "pr" and state.get("pr", {}).get("head_sha"):
        decision = await call_agent("pr-gate", "decide_pr", {"findings": [], "scan_status": "failed",
                                                              "report_status": "defects", "errors": errors}, sid)
        decision.pop("_usage", None)
        bus.emit(sid, "decision", **decision)
        out["decision"] = decision
        out["gate_result"] = await _publish_pr(state, decision, [])
    return out


@node("human_review")
async def human_review(state: ScanState) -> dict:
    """Pause until a reviewer decides. Resume value: {action: approve|reject, user, reason}."""
    sid = state["scan_id"]
    answer = interrupt({"scan_id": sid, "pr": state.get("pr"), "decision": state.get("decision"),
                        "question": "Override the block? A reason is mandatory and is recorded."})
    action, user, reason = answer.get("action"), answer.get("user", "unknown"), answer.get("reason", "")
    mem = get_memory()
    if action != "approve":
        mem.update_run(sid, state["repo"], status="rejected", review={"user": user, "reason": reason,
                                                                       "at": utcnow(), "action": "reject"})
        return {"status": "rejected"}
    decision = await call_agent("pr-gate", "decide_pr",
                                {"override": {"previous": state.get("decision") or {}, "user": user,
                                              "reason": reason}}, sid)
    decision.pop("_usage", None)
    pr = state["pr"]
    mem.add_override(state["repo"], int(pr["number"]), sid, user, reason)
    findings = (state.get("report_draft") or {}).get("findings", [])
    gate = await _publish_pr(state, decision, findings)
    mem.update_run(sid, state["repo"], status="overridden", gate=decision,
                   review={"user": user, "reason": reason, "at": utcnow(), "action": "approve"})
    bus.emit(sid, "decision", **decision)
    return {"decision": decision, "gate_result": gate, "status": "overridden"}


# --------------------------------------------------------------------------- routing
def fan_out(state: ScanState):
    if state.get("errors"):
        return "fail"
    groups = state.get("file_groups") or [{"name": "all", "files": []}]
    base = {k: state[k] for k in ("scan_id", "repo", "mode", "options", "deadline", "repo_id") if k in state}
    return [Send("scan", {**base, "group": g, "n_groups": len(groups)}) for g in groups]


def ok_or_fail(next_node: str):
    def route(state: ScanState) -> str:
        return "fail" if state.get("errors") else next_node
    route.__name__ = f"to_{next_node}"
    return route


def route_after_report_check(state: ScanState) -> str:
    if state.get("errors"):
        return "fail"
    if state.get("report_status") == "approved":
        return "decide_pr" if state.get("mode") == "pr" else "publish"
    limit = int(state.get("options", {}).get("max_report_rebuilds", MAX_REPORT_REBUILDS))
    return "build_report" if state.get("retry_count", 0) <= limit else "fail"


def route_after_publish(state: ScanState) -> str:
    if state.get("errors") and state.get("status") != "completed":
        return "fail"
    if state.get("mode") == "pr" and (state.get("decision") or {}).get("decision") == "block":
        return "human_review"
    return END


def route_after_fail(state: ScanState) -> str:
    return "human_review" if state.get("mode") == "pr" and state.get("decision") else END


def build_graph() -> StateGraph:
    g = StateGraph(ScanState)
    for name, fn in [("prepare_repo", prepare_repo), ("scan", scan), ("validate_findings", validate_findings),
                     ("build_report", build_report), ("validate_report", validate_report), ("decide_pr", decide_pr),
                     ("publish", publish), ("human_review", human_review), ("fail", fail)]:
        g.add_node(name, fn)
    g.add_edge(START, "prepare_repo")
    g.add_conditional_edges("prepare_repo", fan_out, ["scan", "fail"])
    g.add_edge("scan", "validate_findings")
    g.add_conditional_edges("validate_findings", ok_or_fail("build_report"), ["build_report", "fail"])
    g.add_conditional_edges("build_report", ok_or_fail("validate_report"), ["validate_report", "fail"])
    g.add_conditional_edges("validate_report", route_after_report_check,
                            ["decide_pr", "publish", "build_report", "fail"])
    g.add_conditional_edges("decide_pr", ok_or_fail("publish"), ["publish", "fail"])
    g.add_conditional_edges("publish", route_after_publish, ["human_review", "fail", END])
    g.add_conditional_edges("fail", route_after_fail, ["human_review", END])
    g.add_edge("human_review", END)
    return g


def initial_state(scan_id: str, repo: str, ref: str | None, mode: str, options: dict | None = None,
                  pr: dict | None = None) -> ScanState:
    s = get_settings()
    now = time.time()
    return {"scan_id": scan_id, "repo": repo, "ref": ref, "mode": mode, "options": options or {}, "pr": pr,
            "started": now, "deadline": now + float((options or {}).get("timeout_s") or s.scan_timeout_seconds),
            "retry_count": 0, "candidate_findings": [], "scan_results": [], "errors": []}
