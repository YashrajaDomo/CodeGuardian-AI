"""OpenTelemetry for every service (guide Phase 13): traces, metrics and logs to Application Insights.

`configure(service)` enables the Azure Monitor distro when APPLICATIONINSIGHTS_CONNECTION_STRING is set (FastAPI,
httpx and logging instrumented automatically; `service.name` = cloud role in App Insights). Without it, a local SDK
tracer provider still creates real W3C trace ids (stamped on every JSON log line by common/logging.py) and exports
spans over OTLP to Jaeger when OTEL_EXPORTER_OTLP_ENDPOINT is set (docker compose). httpx is instrumented, so the
`traceparent` header carries one trace across orchestrator -> agents -> MCP servers; `instrument_app` adds the
server side to each FastAPI/Starlette app.

Custom metrics (namespace `codeguardian`): scan duration, tokens, tool calls, findings by severity/category, gate
decisions, validator rejections, A2A calls and latency. Every span and metric carries `scan_id` or `mode` dimensions.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from opentelemetry import metrics, trace

_CONFIGURED: dict[str, bool] = {}


def configure(service: str) -> bool:
    """Idempotent. Returns True when exporting to Application Insights."""
    if service in _CONFIGURED:
        return _CONFIGURED[service]
    from common.logging import set_service

    set_service(service)  # every JSON log line names its service (Filebeat -> service.name)
    conn = os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING", "")
    if not conn:
        from common.config import get_settings

        conn = get_settings().applicationinsights_connection_string
    enabled = False
    import logging

    # never export the exporter's own HTTP logs (feedback loop) or per-request SDK chatter
    for noisy in ("azure", "azure.core.pipeline.policies.http_logging_policy", "azure.monitor.opentelemetry.exporter",
                  "httpx", "httpcore", "urllib3", "mcp", "uvicorn.access", "chromadb"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if conn and os.environ.get("OTEL_SDK_DISABLED", "").lower() != "true":
        from azure.monitor.opentelemetry import configure_azure_monitor
        from opentelemetry.sdk.resources import Resource

        configure_azure_monitor(connection_string=conn, logger_name="",  # root logger -> App Insights traces
                                resource=Resource.create({"service.name": service, "service.namespace": "codeguardian"}),
                                enable_live_metrics=False)
        enabled = True
    elif os.environ.get("OTEL_SDK_DISABLED", "").lower() != "true":
        _configure_local(service)
    _CONFIGURED[service] = enabled
    return enabled


def _configure_local(service: str) -> None:
    """SDK tracer provider (real trace ids for logs) + optional OTLP/gRPC export to Jaeger. Never raises."""
    try:
        from opentelemetry.sdk.trace import TracerProvider

        if isinstance(trace.get_tracer_provider(), TracerProvider):  # already set (tests, second service in-process)
            return
        from opentelemetry.sdk.resources import Resource

        tp = TracerProvider(resource=Resource.create({"service.name": service, "service.namespace": "codeguardian"}))
        endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")
        if endpoint:
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            tp.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=True)))
        trace.set_tracer_provider(tp)
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        HTTPXClientInstrumentor().instrument()  # outgoing A2A / MCP calls carry `traceparent`
    except Exception as exc:  # noqa: BLE001 - tracing must never stop a service
        import logging

        logging.getLogger("telemetry").warning("local tracing disabled: %s", exc)


def instrument_app(app: Any, excluded_urls: str = "health,metrics") -> None:
    """Server spans for incoming requests (continues the caller's trace from `traceparent`). Never raises."""
    try:
        from fastapi import FastAPI

        if isinstance(app, FastAPI):
            from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

            FastAPIInstrumentor.instrument_app(app, excluded_urls=excluded_urls, exclude_spans=["receive", "send"])
        else:  # plain Starlette (MCP streamable HTTP app)
            from opentelemetry.instrumentation.asgi import OpenTelemetryMiddleware

            app.add_middleware(OpenTelemetryMiddleware, excluded_urls=excluded_urls, exclude_spans=["receive", "send"])
    except Exception as exc:  # noqa: BLE001
        import logging

        logging.getLogger("telemetry").warning("request tracing disabled: %s", exc)


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None


def tracer():
    return trace.get_tracer("codeguardian")


@lru_cache(maxsize=1)
def _instruments() -> dict[str, Any]:
    m = metrics.get_meter("codeguardian")
    return {
        "scan_duration": m.create_histogram("codeguardian.scan.duration", unit="s", description="End-to-end scan duration"),
        "scans": m.create_counter("codeguardian.scans", description="Scans by mode and final status"),
        "tokens": m.create_counter("codeguardian.tokens", unit="{token}", description="LLM tokens used per scan"),
        "tool_calls": m.create_counter("codeguardian.tool_calls", description="MCP tool calls"),
        "findings": m.create_counter("codeguardian.findings", description="Reported findings by severity and category"),
        "decisions": m.create_counter("codeguardian.gate.decisions", description="PR gate decisions"),
        "rejections": m.create_counter("codeguardian.validator.rejections", description="Candidates rejected by the validator"),
        "candidates": m.create_counter("codeguardian.validator.candidates", description="Candidates sent to the validator"),
        "a2a_calls": m.create_counter("codeguardian.a2a.calls", description="A2A task calls by agent, skill and status"),
        "a2a_latency": m.create_histogram("codeguardian.a2a.duration", unit="s", description="A2A task latency"),
    }


@contextmanager
def span(name: str, **attrs: Any):
    with tracer().start_as_current_span(name) as sp:
        for k, v in attrs.items():
            if v is not None:
                sp.set_attribute(k, v if isinstance(v, str | int | float | bool) else str(v))
        yield sp


def record_a2a(agent: str, skill: str, status: str, duration_s: float, mode: str) -> None:
    i = _instruments()
    attrs = {"agent": agent, "skill": skill, "status": status, "mode": mode}
    i["a2a_calls"].add(1, attrs)
    i["a2a_latency"].record(duration_s, attrs)


def record_scan(mode: str, status: str, duration_s: float | None, tokens: dict | None, summary: dict | None,
                tool_calls: int = 0, rejected: int = 0, decision: str | None = None) -> None:
    i = _instruments()
    base = {"mode": mode or "full", "status": status}
    i["scans"].add(1, base)
    if duration_s:
        i["scan_duration"].record(float(duration_s), base)
    for kind in ("prompt", "completion"):  # split so the workbook can price input/output tokens separately
        n = int((tokens or {}).get(f"{kind}_tokens", 0) or 0)
        if n:
            i["tokens"].add(n, {"mode": base["mode"], "kind": kind})
    if tool_calls:
        i["tool_calls"].add(int(tool_calls), {"mode": base["mode"]})
    for sev, n in ((summary or {}).get("by_severity") or {}).items():
        if n:
            i["findings"].add(int(n), {"severity": sev, "mode": base["mode"]})
    total = int((summary or {}).get("total", 0) or 0)
    i["candidates"].add(total + int(rejected or 0), {"mode": base["mode"]})
    if rejected:
        i["rejections"].add(int(rejected), {"mode": base["mode"]})
    if decision:
        i["decisions"].add(1, {"decision": decision})
