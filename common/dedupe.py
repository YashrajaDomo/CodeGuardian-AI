"""Merge duplicate findings reported by several tools for the same issue."""
from __future__ import annotations

from common.models import SEVERITY_ORDER, Finding

FAMILY = {"bare-except": "swallowed-exception"}
# tools whose location points at the sink/defining line are preferred as the primary record
TOOL_PRIORITY = ["cg-rules", "semgrep", "llm-review", "bandit", "ruff", "gitleaks", "pip-audit"]


def _family(f: Finding) -> str:
    c = f.concept or f.cwe or f.rule_id or f.title
    return FAMILY.get(c, c)


def _rank(f: Finding) -> int:
    tool = f.tools[0] if f.tools else ""
    return TOOL_PRIORITY.index(tool) if tool in TOOL_PRIORITY else len(TOOL_PRIORITY)


def merge_findings(findings: list[Finding], line_window: int = 2) -> list[Finding]:
    groups: list[list[Finding]] = []
    for f in sorted(findings, key=lambda x: (x.file_path, _family(x), x.start_line)):
        for g in groups:
            head = g[0]
            group_tools = {t for x in g for t in x.tools}
            same_line = any(x.start_line == f.start_line for x in g)
            # a tool never duplicates itself: its findings on different lines are distinct issues
            if head.file_path == f.file_path and _family(head) == _family(f) \
                    and abs(head.start_line - f.start_line) <= line_window \
                    and (same_line or not (group_tools & set(f.tools))):
                g.append(f)
                break
        else:
            groups.append([f])
    merged = []
    for g in groups:
        primary = min(g, key=_rank).model_copy(deep=True)
        tools: list[str] = []
        for f in g:
            for t in f.tools:
                if t not in tools:
                    tools.append(t)
        primary.tools = tools
        primary.severity = min((f.severity for f in g), key=lambda s: SEVERITY_ORDER[s])
        primary.citations = primary.citations or next((f.citations for f in g if f.citations), [])
        primary.cwe = primary.cwe or next((f.cwe for f in g if f.cwe), None)
        primary.owasp = primary.owasp or next((f.owasp for f in g if f.owasp), None)
        rules = sorted({f.rule_id for f in g if f.rule_id})
        if len(rules) > 1:
            primary.extra = {**primary.extra, "related_rules": rules}
        merged.append(primary)
    return sorted(merged, key=lambda f: f.sort_key())
