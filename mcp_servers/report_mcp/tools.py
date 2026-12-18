"""report-mcp tools: save, fetch and list reports in Blob Storage (or the local reports folder)."""
from __future__ import annotations

import base64
import re

from common.storage import get_storage

NAME_RE = re.compile(r"^[A-Za-z0-9_\-/]{1,200}\.(html|pdf|json)$")
TYPES = {"html": "text/html; charset=utf-8", "pdf": "application/pdf", "json": "application/json"}


def save_report(name: str, content: str, encoding: str = "utf-8") -> dict:
    """Save a report file (html/json as text, pdf as base64 with encoding='base64')."""
    if not NAME_RE.match(name) or ".." in name:
        raise ValueError("invalid report name")
    data = base64.b64decode(content) if encoding == "base64" else content.encode("utf-8")
    url = get_storage().save(name, data, TYPES[name.rsplit(".", 1)[1]])
    return {"name": name, "url": url, "bytes": len(data)}


def get_report(name: str) -> dict:
    """Fetch a report file (pdf returned base64-encoded)."""
    if not NAME_RE.match(name) or ".." in name:
        raise ValueError("invalid report name")
    data = get_storage().get(name)
    if data is None:
        return {"name": name, "exists": False}
    if name.endswith(".pdf"):
        return {"name": name, "exists": True, "encoding": "base64", "content": base64.b64encode(data).decode()}
    return {"name": name, "exists": True, "encoding": "utf-8", "content": data.decode("utf-8")}


def list_reports(prefix: str = "") -> dict:
    """List stored report files under an optional prefix (scan id)."""
    return {"reports": get_storage().list(prefix)}


TOOLS = {"save_report": save_report, "get_report": get_report, "list_reports": list_reports}
