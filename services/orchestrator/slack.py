"""Optional Slack notifications for terminal scan and PR-gate outcomes."""
from __future__ import annotations

import re
from urllib.parse import quote

import httpx

from common.config import Settings, get_settings
from common.logging import get_logger, log

logger = get_logger("orchestrator.slack")
_TRACE_ID = re.compile(r"[0-9a-fA-F]{32}\Z")


def notification_text(run: dict, settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    scan_id = str(run.get("scan_id") or "unknown")
    status = run.get("status") or "unknown"
    mode = run.get("mode") or "full"
    gate = run.get("gate") or run.get("decision") or {}
    decision = gate.get("decision") if isinstance(gate, dict) else None

    if status == "awaiting_review":
        title = "PR blocked - human review required"
    elif status == "overridden":
        title = "PR block overridden"
    elif status == "rejected":
        title = "PR override rejected"
    elif status == "failed":
        title = "Scan failed - PR gate fails closed"
    elif decision == "block":
        title = "PR blocked"
    elif mode == "pr":
        title = "PR approved"
    else:
        title = "Scan completed"

    lines = [f"*{title}*", f"Scan: `{scan_id}`", f"Mode: `{mode}`"]
    pr = run.get("pr") or {}
    if pr.get("number") is not None:
        lines.append(f"PR: `#{pr['number']}`")
    if decision:
        lines.append(f"Decision: `{decision}`")

    summary = run.get("summary") or {}
    if "total" in summary:
        by_severity = summary.get("by_severity") or {}
        lines.append(
            "Findings: {total} (critical: {critical}, major: {major})".format(
                total=int(summary.get("total") or 0),
                critical=int(by_severity.get("critical") or 0),
                major=int(by_severity.get("major") or 0),
            )
        )

    report_path = (run.get("urls") or {}).get("html")
    if report_path and scan_id != "unknown":
        report_url = f"{settings.ui_base_url.rstrip('/')}/reports/{quote(scan_id, safe='')}"
        lines.append(f"<{report_url}|Open report>")

    trace_id = str(run.get("trace_id") or "")
    if _TRACE_ID.fullmatch(trace_id):
        if settings.jaeger_ui_url:
            trace_url = f"{settings.jaeger_ui_url.rstrip('/')}/trace/{trace_id}"
            lines.append(f"Trace: <{trace_url}|{trace_id}>")
        else:
            lines.append(f"Trace ID: `{trace_id}`")

    return "\n".join(lines)


async def notify_scan(run: dict) -> None:
    """Post one final outcome to Slack when configured; notification failures never affect a scan."""
    settings = get_settings()
    webhook_url = settings.secret("SLACK_WEBHOOK_URL")
    text = notification_text(run, settings)
    if not webhook_url:  # no webhook: the exact message is still visible in the logs (Kibana: cg.logger "orchestrator.slack")
        log(logger, "Slack notification skipped (SLACK_WEBHOOK_URL not set)", scan_id=run.get("scan_id"),
            status=run.get("status"), preview=text)
        return

    payload = {"text": text}
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(webhook_url, json=payload)
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        log(logger, "Slack notification rejected", scan_id=run.get("scan_id"),
            status_code=exc.response.status_code)
    except (httpx.RequestError, httpx.InvalidURL) as exc:
        log(logger, "Slack notification delivery failed", scan_id=run.get("scan_id"),
            error_type=type(exc).__name__)
    else:
        log(logger, "Slack notification sent", scan_id=run.get("scan_id"), status=run.get("status"))
