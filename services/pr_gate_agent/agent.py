"""PR Gate Agent: turns a gate decision into GitHub results through github-mcp
(check run conclusion + line annotations, review APPROVE / REQUEST_CHANGES, summary comment)."""
from __future__ import annotations

from common.mcp_client import MCPToolbox
from common.models import Finding
from services.pr_gate_agent.policy import BLOCK, OVERRIDE

SEV_ICON = {"critical": "🔴", "major": "🟠", "minor": "🟡", "info": "⚪"}
ANNOTATION_LEVEL = {"critical": "failure", "major": "failure", "minor": "warning", "info": "notice"}


def summary_markdown(decision: dict, findings: list[Finding], report_url: str | None, scan_id: str) -> str:
    counts = decision.get("counts", {})
    head = {"approve": "✅ Approved", "approve_with_warnings": "✅ Approved with warnings",
            "block": "⛔ Blocked", "approve_override": "✅ Approved by reviewer override"}[decision["decision"]]
    lines = [f"## CodeGuardian AI: {head}", "", decision["reason"], "",
             "| Severity | Count |", "|---|---|"]
    lines += [f"| {SEV_ICON[k]} {k} | {counts.get(k, 0)} |" for k in ("critical", "major", "minor", "info")]
    blocking = [f for f in findings if f.id in set(decision.get("blocking", []))]
    if blocking:
        lines += ["", "### Blocking findings"]
        lines += [f"- **{f.severity.value}** `{f.file_path}:{f.start_line}` {f.title} ({f.cwe or f.rule_id or ''})"
                  for f in blocking[:20]]
    if report_url:
        lines += ["", f"[Full report]({report_url}) · scan `{scan_id}`"]
    return "\n".join(lines)


def annotations(findings: list[Finding], decision: dict) -> list[dict]:
    out = []
    for f in findings:
        if f.severity.value == "info" and decision["decision"] == BLOCK:
            continue
        out.append({"path": f.file_path, "start_line": f.start_line, "end_line": max(f.end_line, f.start_line),
                    "annotation_level": ANNOTATION_LEVEL[f.severity.value],
                    "title": f"[{f.severity.value}] {f.title}"[:255],
                    "message": f"{f.explanation[:600]}\n\nFix: {f.suggested_fix[:300]}"})
    return out[:200]


async def publish_result(toolbox: MCPToolbox, pr: dict, decision: dict, findings: list[Finding],
                         report_url: str | None, scan_id: str) -> dict:
    owner, repo, number = pr["owner"], pr["repo"], int(pr["number"])
    body = summary_markdown(decision, findings, report_url, scan_id)
    check_id = pr.get("check_run_id")
    if not check_id:
        created = await toolbox.call("github", "create_check_run", owner=owner, repo=repo, head_sha=pr["head_sha"],
                                     status="in_progress", details_url=report_url)
        check_id = created.get("id")
    check = await toolbox.call("github", "update_check_run", owner=owner, repo=repo, check_run_id=check_id,
                               status="completed", conclusion=decision["conclusion"],
                               title=f"CodeGuardian AI: {decision['decision'].replace('_', ' ')}",
                               summary=body, annotations=annotations(findings, decision))
    review = await toolbox.call("github", "submit_review", owner=owner, repo=repo, number=number,
                                event=decision["review_event"], body=body, commit_id=pr.get("head_sha"))
    comment = None
    if decision["decision"] in (BLOCK, OVERRIDE):
        comment = await toolbox.call("github", "post_comment", owner=owner, repo=repo, number=number, body=body)
    return {"check_run_id": check_id, "check": check, "review": review, "comment": comment,
            "decision": decision["decision"]}
