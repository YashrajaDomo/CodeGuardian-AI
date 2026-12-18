"""Phase 13: custom OpenTelemetry metrics and spans are emitted for scans and A2A hops (exported to App Insights in Azure)."""
from __future__ import annotations

from langgraph.checkpoint.memory import InMemorySaver
from opentelemetry import metrics
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from tests.conftest import SPANS  # session-wide in-memory tracer provider

READER = InMemoryMetricReader()
metrics.set_meter_provider(MeterProvider(metric_readers=[READER]))


def _metric_names() -> set[str]:
    data = READER.get_metrics_data()
    return {m.name for rm in data.resource_metrics for sm in rm.scope_metrics for m in sm.metrics}


async def test_scan_emits_spans_and_metrics(fresh_memory):
    from services.orchestrator.runner import Orchestrator

    orch = Orchestrator(InMemorySaver())
    sid = await orch.start("local:pr", None, "pr", {}, {"owner": "demo", "repo": "otel", "number": 1}, wait=True)
    names = _metric_names()
    assert {"codeguardian.scans", "codeguardian.a2a.calls", "codeguardian.a2a.duration", "codeguardian.findings",
            "codeguardian.gate.decisions", "codeguardian.scan.duration"} <= names
    spans = [s for s in SPANS.get_finished_spans() if s.attributes.get("scan_id") == sid]
    span_names = {s.name for s in spans}
    assert {"node.prepare_repo", "node.decide_pr", "a2a.scanner.scan_diff", "a2a.pr-gate.decide_pr"} <= span_names


def test_configure_is_noop_without_connection_string(monkeypatch):
    from common import telemetry

    monkeypatch.delenv("APPLICATIONINSIGHTS_CONNECTION_STRING", raising=False)
    telemetry._CONFIGURED.pop("unit-test", None)
    assert telemetry.configure("unit-test") is False


async def test_token_budget_stops_llm_but_scan_still_completes(fresh_memory, monkeypatch):
    """Cost control: with a tiny per-scan budget the LLM is skipped, static findings and the gate still work."""
    from common.config import reset_settings
    from common.llm import TokenBudgetExceeded, check_budget, new_usage_scope
    from services.orchestrator.runner import Orchestrator

    new_usage_scope(0)
    try:
        check_budget()
        raise AssertionError("budget not enforced")
    except TokenBudgetExceeded:
        pass
    monkeypatch.setenv("MAX_TOKENS_PER_SCAN", "1")
    reset_settings()
    orch = Orchestrator(InMemorySaver())
    sid = await orch.start("local:pr", None, "pr", {}, {"owner": "demo", "repo": "budget", "number": 1}, wait=True)
    st = await orch.state(sid)
    assert st["decision"]["decision"] == "block"  # deterministic SQL-injection finding still blocks the PR


async def test_scan_is_one_trace_and_its_id_is_stored(fresh_memory):
    """Every node and A2A span of a scan shares the root `scan` span's trace id, saved on the run record."""
    from common.memory import get_memory
    from services.orchestrator.runner import Orchestrator

    orch = Orchestrator(InMemorySaver())
    sid = await orch.start("local:pr", None, "pr", {}, {"owner": "demo", "repo": "otel", "number": 2}, wait=True)
    tid = get_memory().get_run(sid)["trace_id"]
    assert len(tid) == 32 and int(tid, 16)
    spans = [s for s in SPANS.get_finished_spans() if s.attributes.get("scan_id") == sid]
    roots = [s for s in spans if s.name == "scan"]
    assert len(roots) == 1 and roots[0].parent is None
    assert {format(s.context.trace_id, "032x") for s in spans} == {tid}


def test_log_lines_carry_trace_and_span_ids():
    import json
    import logging

    from common.logging import JsonFormatter
    from common.telemetry import tracer

    rec = logging.LogRecord("t", logging.INFO, __file__, 1, "hello", None, None)
    assert "trace_id" not in json.loads(JsonFormatter().format(rec))  # no active span -> no ids
    with tracer().start_as_current_span("unit") as sp:
        line = json.loads(JsonFormatter().format(rec))
    ctx = sp.get_span_context()
    assert line["trace_id"] == format(ctx.trace_id, "032x") and line["span_id"] == format(ctx.span_id, "016x")


def test_incoming_traceparent_is_continued():
    """instrument_app: an agent/MCP server joins the caller's trace from the W3C traceparent header."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    from common.telemetry import current_trace_id, instrument_app

    caller = "4bf92f3577b34da6a3ce929d0e0e4736"
    header = {"traceparent": f"00-{caller}-00f067aa0ba902b7-01"}

    api = FastAPI()

    @api.get("/t")
    def t() -> dict:
        return {"trace_id": current_trace_id()}

    instrument_app(api)
    assert TestClient(api).get("/t", headers=header).json()["trace_id"] == caller

    async def mcp_like(_req):  # noqa: ANN001 - plain Starlette, like FastMCP's streamable HTTP app
        return JSONResponse({"trace_id": current_trace_id()})

    star = Starlette(routes=[Route("/mcp", mcp_like)])
    instrument_app(star)
    assert TestClient(star).get("/mcp", headers=header).json()["trace_id"] == caller


def test_log_lines_name_their_service():
    """Filebeat keeps only app=codeguardian lines and takes service.name from them (no Docker API needed)."""
    import json
    import logging

    from common import telemetry
    from common.logging import JsonFormatter

    telemetry._CONFIGURED.pop("svc-test", None)
    telemetry.configure("svc-test")
    line = json.loads(JsonFormatter().format(logging.LogRecord("t", logging.INFO, __file__, 1, "hi", None, None)))
    assert line["app"] == "codeguardian" and line["service"] == "svc-test"
