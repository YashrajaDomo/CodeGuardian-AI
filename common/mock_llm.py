"""Deterministic heuristics behind HeuristicChatModel (offline stand-in for the LLM).

Each handler receives the JSON payload the agent placed in <data>...</data> and returns a dict that
matches the structured-output schema the agent requested, exactly like the real model would.
"""
from __future__ import annotations

import re
from typing import Any

PLACEHOLDERS = {"", "changeme", "change-me", "xxx", "<secret>", "todo", "none", "null", "example", "dummy"}
SECURITY_WORDS = ("token", "password", "secret", "nonce", "salt", "otp", "session", "key", "csrf")


def _strip_numbers(code: str) -> list[tuple[int, str]]:
    out = []
    for raw in code.splitlines():
        m = re.match(r"^\s*(\d+):\s?(.*)$", raw)
        if m:
            out.append((int(m.group(1)), m.group(2)))
    return out


# ---------------------------------------------------------------- FileReview (scanner)
def file_review(data: dict) -> dict:
    knowledge = data.get("knowledge", [])
    refinements = []
    for hint in data.get("hints", []):
        k = next((p for p in knowledge if p.get("cwe_id") and p.get("cwe_id") == hint.get("cwe")), None)
        expl = hint.get("explanation", "").strip()
        if k:
            content = k.get("content", "").replace("\n", " ").strip()
            title = k.get("title", "")
            if title and content.startswith(title):
                content = content[len(title):].lstrip(". ")
            first = re.split(r"(?<=[.!?])\s", content)[0][:240]
            expl = f"{expl} {first} (see: {k.get('title') or k.get('source')})".strip()
        refinements.append({"hint_id": hint["id"], "explanation": expl,
                            "suggested_fix": hint.get("suggested_fix", ""), "fix_example": hint.get("fix_example")})
    return {"additional": _null_deref_issues(data.get("code", "")), "refinements": refinements}


def _null_deref_issues(code: str) -> list[dict]:
    """Find values from functions that may `return None` being dereferenced without a check."""
    lines = _strip_numbers(code)
    may_none: set[str] = set()
    current = None
    for _, t in lines:
        m = re.match(r"^\s*def\s+(\w+)\s*\(", t)
        if m:
            current = m.group(1)
        elif current and re.search(r"\breturn\s+None\b|\breturn\s*$", t):
            may_none.add(current)
    issues = []
    if not may_none:
        return issues
    for idx, (_no, t) in enumerate(lines):
        m = re.match(r"^\s*(\w+)\s*=\s*(\w+)\s*\(", t)
        if not m or m.group(2) not in may_none:
            continue
        var = m.group(1)
        for no2, t2 in lines[idx + 1: idx + 6]:
            if re.search(rf"\bif\s+(not\s+)?{var}\b|\b{var}\s+is\s+(not\s+)?None|\b{var}\s+or\b", t2):
                break
            if re.search(rf"\b{var}\s*(\[|\.\w)", t2):
                issues.append({
                    "category": "bug", "severity": "major",
                    "title": f"Possible None dereference of '{var}'",
                    "start_line": no2, "end_line": no2, "evidence": t2.strip(),
                    "explanation": (f"'{m.group(2)}()' can return None, but '{var}' is used on line {no2} without a "
                                    "None check, which raises TypeError/AttributeError at runtime."),
                    "cwe": "CWE-476",
                    "suggested_fix": f"Check the result before use, e.g. `if {var} is None: raise NotFoundError(...)`.",
                })
                break
    return issues


# ---------------------------------------------------------------- ValidationVerdict (code validator)
def validation_verdict(data: dict) -> dict:
    f = data.get("finding", {})
    sa = data.get("static_analysis", {}) or {}
    concept = f.get("concept") or ""
    sev = f.get("severity", "minor")
    tools = f.get("tools", [])
    path = (f.get("file_path") or "").replace("\\", "/")
    base_conf = min(0.98, 0.72 + 0.08 * max(0, len(set(tools)) - 1))

    def verdict(real: bool, reach: bool, mitigated: bool, conf: float, why: str, severity: str | None = None) -> dict:
        return {"is_real": real, "reachable": reach, "mitigated": mitigated, "final_severity": severity or sev,
                "confidence": round(conf, 2), "justification": why}

    is_test = bool(re.search(r"(^|/)(tests?|testing)/|(^|/)test_[^/]+\.py$|_test\.py$", path))
    if is_test and f.get("category") == "vulnerability":
        return verdict(False, False, False, 0.85, "Located in test code/fixtures; not shipped or reachable in production.")
    if sa.get("mitigations"):
        return verdict(False, False, True, 0.85, "Mitigation present: " + ", ".join(sa["mitigations"]))
    if concept in ("sql-injection", "command-injection", "code-injection"):
        if sa.get("tainted") is False:
            return verdict(False, False, False, 0.82,
                           "Only constants/literals reach the sink; no user-controlled data is involved.")
        conf = base_conf + (0.12 if sa.get("tainted") else 0.0)
        src = ", ".join(sa.get("sources", [])) or "function input"
        return verdict(True, bool(sa.get("tainted", True)), False, min(conf, 0.98),
                       f"User-influenced value ({src}) flows into the sink without parameterisation/escaping.")
    if concept == "weak-random" and not sa.get("security_context"):
        return verdict(False, False, False, 0.8, "Random values are not used for a security purpose here.")
    if concept == "hardcoded-secret" and sa.get("placeholder"):
        return verdict(False, False, False, 0.8, "Value is an empty placeholder, not a real credential.")
    why = {
        "vulnerability": "The flagged construct is present and exploitable as described.",
        "bug": "The code path is live and the defect will trigger under normal inputs.",
        "error": "Errors are silently discarded, hiding failures.",
        "code_smell": "Maintainability issue confirmed in the surrounding code.",
    }.get(f.get("category", ""), "Confirmed by surrounding code.")
    return verdict(True, True, False, base_conf, why)


# ---------------------------------------------------------------- ReportJudgement (report validator)
def report_judgement(data: dict) -> dict:
    issues = []
    for f in data.get("findings", []):
        expl, fix, ev = f.get("explanation", ""), f.get("suggested_fix", ""), f.get("evidence", "")
        if len(expl.strip()) < 25:
            issues.append({"finding_id": f.get("id", "?"), "problem": "Explanation too short to be actionable."})
        if not fix.strip() or fix.strip() == ev.strip():
            issues.append({"finding_id": f.get("id", "?"), "problem": "Suggested fix missing or repeats the evidence."})
    return {"issues": issues, "clarity_ok": not issues}


# ---------------------------------------------------------------- PR gate summary / free text
def free_text(data: dict, messages: Any) -> str:
    if "decision" in data:
        return f"Decision: {data['decision']}. " + data.get("summary", "")
    return "OK"


HANDLERS = {
    "FileReview": file_review,
    "ValidationVerdict": validation_verdict,
    "ReportJudgement": report_judgement,
}
