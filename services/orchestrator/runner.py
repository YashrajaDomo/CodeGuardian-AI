"""Runs LangGraph scans as background tasks: start, resume after human review, status and event persistence."""
from __future__ import annotations

import asyncio
import uuid
from typing import Any

from langgraph.types import Command

from common.a2a import start_budget, trace_sink
from common.logging import correlation_id, get_logger, log
from common.memory import get_memory
from common.models import utcnow
from services.orchestrator.events import bus
from services.orchestrator.graph import build_graph, initial_state
from services.orchestrator.slack import notify_scan

logger = get_logger("orchestrator.runner")


class Orchestrator:
    def __init__(self, checkpointer: Any) -> None:
        self.graph = build_graph().compile(checkpointer=checkpointer)
        self.tasks: dict[str, asyncio.Task] = {}

    @staticmethod
    def _config(scan_id: str) -> dict:
        return {"configurable": {"thread_id": scan_id}, "recursion_limit": 80}

    async def start(self, repo: str, ref: str | None = None, mode: str = "full", options: dict | None = None,
                    pr: dict | None = None, scan_id: str | None = None, wait: bool = False) -> str:
        scan_id = scan_id or f"scan-{uuid.uuid4().hex[:12]}"
        get_memory().update_run(scan_id, repo, status="running", mode=mode, ref=ref, pr=pr, options=options or {},
                                started_at=utcnow(), created_at=utcnow())
        bus.emit(scan_id, "run_started", repo=repo, mode=mode, ref=ref, pr=pr)
        state = initial_state(scan_id, repo, ref, mode, options, pr)
        task = asyncio.create_task(self._run(scan_id, repo, state))
        self.tasks[scan_id] = task
        task.add_done_callback(lambda _t: self.tasks.pop(scan_id, None))
        if wait:
            await task
        return scan_id

    async def resume(self, scan_id: str, answer: dict, wait: bool = True) -> dict:
        snap = await self.graph.aget_state(self._config(scan_id))
        if not snap.next or "human_review" not in snap.next:
            raise ValueError("scan is not waiting for a human review")
        repo = snap.values.get("repo", "")
        bus.load(scan_id, (get_memory().get_run(scan_id) or {}).get("events", []))
        bus.emit(scan_id, "review_submitted", action=answer.get("action"), user=answer.get("user"))
        task = asyncio.create_task(self._run(scan_id, repo, Command(resume=answer)))
        self.tasks[scan_id] = task
        if wait:
            await task
        return await self.state(scan_id)

    async def _run(self, scan_id: str, repo: str, inp: Any) -> None:
        """One root span per run (new trace, not the POST /scans request's): every node, A2A hop and MCP tool call of
        the scan shares its trace id, which is stored on the run and printed in every log line."""
        from opentelemetry import context as otel_context

        from common.telemetry import current_trace_id, tracer

        resumed = isinstance(inp, Command)
        with tracer().start_as_current_span("scan.resume" if resumed else "scan", context=otel_context.Context(),
                                            attributes={"scan_id": scan_id, "repo": repo}):
            tid = current_trace_id()
            if tid:
                run = get_memory().get_run(scan_id) or {}
                get_memory().update_run(scan_id, repo, trace_id=tid, trace_ids=[*(run.get("trace_ids") or []), tid])
            correlation_id.set(scan_id)
            log(logger, "scan run started", scan_id=scan_id, resumed=resumed)
            await self._run_graph(scan_id, repo, inp)

    async def _run_graph(self, scan_id: str, repo: str, inp: Any) -> None:
        trace_sink.set(lambda rec: bus.emit(scan_id, "a2a", **rec))
        start_budget(sum(int((e.get("usage") or {}).get("total_tokens", 0) or 0)  # resume keeps spent tokens
                         for e in bus.all(scan_id) if e["type"] == "a2a"))
        cfg = self._config(scan_id)
        status = "failed"
        try:
            await self.graph.ainvoke(inp, cfg)
            snap = await self.graph.aget_state(cfg)
            if snap.next and "human_review" in snap.next:
                status = "awaiting_review"
                interrupt_payload = snap.tasks[0].interrupts[0].value if snap.tasks and snap.tasks[0].interrupts else {}
                events = bus.all(scan_id)  # persist trace with the status, so readers never see one without the other
                get_memory().update_run(scan_id, repo, status=status, decision=interrupt_payload.get("decision"),
                                        events=events, trace=[e for e in events if e["type"] == "a2a"])
            else:
                status = snap.values.get("status", "failed")
        except Exception as exc:  # graph-level failure: fail closed
            log(logger, "graph run failed", error=str(exc))
            get_memory().update_run(scan_id, repo, status="failed", errors=[f"orchestrator: {exc}"],
                                    finished_at=utcnow())
        finally:
            events = bus.all(scan_id)
            bus.emit(scan_id, "run_finished", status=status)
            self._record_metrics(scan_id, status)
            get_memory().update_run(scan_id, repo, events=events + bus.since(scan_id, len(events)),
                                    trace=[e for e in events if e["type"] == "a2a"])
            run = get_memory().get_run(scan_id)
            if run:
                await notify_scan(run)

    @staticmethod
    def _record_metrics(scan_id: str, status: str) -> None:
        """Custom metrics for the App Insights workbook; never breaks a scan."""
        try:
            from common.telemetry import record_scan

            run = get_memory().get_run(scan_id) or {}
            stats = run.get("stats") or {}
            record_scan(run.get("mode") or "full", status, run.get("duration_s") or stats.get("duration_s"),
                        run.get("tokens") or stats.get("tokens"), run.get("summary"),
                        tool_calls=int(stats.get("tool_calls", 0) or 0),
                        rejected=int(run.get("rejected", 0) or 0),
                        decision=(run.get("decision") or {}).get("decision"))
        except Exception as exc:  # noqa: BLE001
            log(logger, "metrics failed", error=str(exc))

    async def state(self, scan_id: str) -> dict:
        run = get_memory().get_run(scan_id)
        if not run:
            raise KeyError(scan_id)
        snap = await self.graph.aget_state(self._config(scan_id))
        values = snap.values or {}
        live = [e for e in bus.all(scan_id) if e["type"] == "a2a"]  # in-memory bus is ahead of the stored record
        trace = live if len(live) > len(run.get("trace") or []) else run.get("trace") or []
        running = scan_id in self.tasks and not self.tasks[scan_id].done()
        return {**run, "trace": trace, "next": list(snap.next or []), "running": running,
                "decision": values.get("decision") or run.get("decision") or run.get("gate"),
                "report_status": values.get("report_status"), "retry_count": values.get("retry_count", 0),
                "groups": [g["name"] for g in values.get("file_groups", [])]}
