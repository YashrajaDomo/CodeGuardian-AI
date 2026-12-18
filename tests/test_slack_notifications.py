from __future__ import annotations

import httpx

from common.config import Settings, reset_settings
from services.orchestrator import slack


def test_notification_text_includes_report_and_trace_links():
    settings = Settings(
        use_mocks=True,
        ui_base_url="http://localhost:8081",
        jaeger_ui_url="http://localhost:16686",
    )
    run = {
        "scan_id": "scan-123",
        "status": "awaiting_review",
        "mode": "pr",
        "pr": {"number": 1},
        "gate": {"decision": "block"},
        "summary": {"total": 3, "by_severity": {"critical": 1, "major": 2}},
        "urls": {"html": "/reports/scan-123.html"},
        "trace_id": "a" * 32,
    }

    text = slack.notification_text(run, settings)

    assert "PR blocked - human review required" in text
    assert "PR: `#1`" in text
    assert "Findings: 3 (critical: 1, major: 2)" in text
    assert "http://localhost:8081/reports/scan-123" in text
    assert f"http://localhost:16686/trace/{'a' * 32}" in text


async def test_notify_scan_posts_to_configured_webhook(monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/test")
    monkeypatch.setenv("UI_BASE_URL", "http://localhost:8081")
    monkeypatch.setenv("JAEGER_UI_URL", "http://localhost:16686")
    reset_settings()
    requests = []
    real_async_client = httpx.AsyncClient

    class CaptureClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, json):
            requests.append((url, json))
            return httpx.Response(200, request=httpx.Request("POST", url), text="ok")

    monkeypatch.setattr(slack.httpx, "AsyncClient", lambda **_kwargs: CaptureClient())
    try:
        await slack.notify_scan({"scan_id": "scan-9", "status": "completed", "mode": "full"})
    finally:
        monkeypatch.setattr(slack.httpx, "AsyncClient", real_async_client)
        reset_settings()

    assert len(requests) == 1
    assert requests[0][0] == "https://hooks.slack.com/services/test"
    assert "Scan completed" in requests[0][1]["text"]


async def test_notify_scan_logs_http_failure_without_raising(monkeypatch, caplog):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/test")
    reset_settings()
    logs = []

    def capture_log(_logger, message, **fields):
        logs.append((message, fields))

    class FailingClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, json):
            request = httpx.Request("POST", url)
            return httpx.Response(503, request=request)

    monkeypatch.setattr(slack.httpx, "AsyncClient", lambda **_kwargs: FailingClient())
    monkeypatch.setattr(slack, "log", capture_log)

    await slack.notify_scan({"scan_id": "scan-10", "status": "failed"})

    assert logs == [("Slack notification rejected", {"scan_id": "scan-10", "status_code": 503})]
    reset_settings()


async def test_notify_scan_without_webhook_logs_preview(monkeypatch):
    """No SLACK_WEBHOOK_URL: nothing is sent, but the exact message is logged (visible in Kibana for the demo)."""
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    reset_settings()
    logs = []
    monkeypatch.setattr(slack, "log", lambda _logger, message, **fields: logs.append((message, fields)))
    try:
        await slack.notify_scan({"scan_id": "scan-1", "status": "awaiting_review", "mode": "pr"})
    finally:
        reset_settings()
    assert logs and "not set" in logs[0][0]
    assert "PR blocked - human review required" in logs[0][1]["preview"]
