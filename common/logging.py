"""JSON logging with a correlation id (scan_id) and the OpenTelemetry trace/span ids, both of which follow a scan
across services (the trace id comes from the W3C `traceparent` header, see common/telemetry.py)."""
from __future__ import annotations

import contextvars
import json
import logging
import sys

correlation_id: contextvars.ContextVar[str] = contextvars.ContextVar("correlation_id", default="-")
# Set once per process by common.telemetry.configure(<service>). Filebeat keeps only lines with app=codeguardian and
# takes service.name from "service", so it never needs the Docker API to know which container wrote a line.
_SERVICE: dict[str, str] = {}


def set_service(name: str) -> None:
    _SERVICE["name"] = name

_SECRET_KEYS = ("secret", "token", "password", "key")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "correlation_id": correlation_id.get(),
        }
        if _SERVICE:
            payload.update(app="codeguardian", service=_SERVICE["name"])
        payload.update(_trace_ids())
        for k, v in getattr(record, "fields", {}).items():
            payload[k] = "***" if any(s in k.lower() for s in _SECRET_KEYS) else v
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def _trace_ids() -> dict:
    try:
        from opentelemetry import trace

        ctx = trace.get_current_span().get_span_context()
    except Exception:  # noqa: BLE001 - logging never fails because of tracing
        return {}
    if not ctx.is_valid:
        return {}
    return {"trace_id": format(ctx.trace_id, "032x"), "span_id": format(ctx.span_id, "016x")}


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logging.getLogger().handlers:
        from common.config import get_settings

        h = logging.StreamHandler(sys.stdout)
        h.setFormatter(JsonFormatter())
        root = logging.getLogger()
        root.addHandler(h)
        root.setLevel(get_settings().log_level)
        for noisy in ("httpx", "httpcore", "chromadb", "azure", "urllib3", "mcp"):
            logging.getLogger(noisy).setLevel(logging.WARNING)
    return logger


def log(logger: logging.Logger, msg: str, level: int = logging.INFO, **fields) -> None:
    flat = {f"cg_{k}": v for k, v in fields.items()
            if isinstance(v, str | int | float | bool) and not any(s in k.lower() for s in _SECRET_KEYS)}
    logger.log(level, msg, extra={"fields": fields, "scan_id": correlation_id.get(), **flat})
