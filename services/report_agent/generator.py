"""Report Generator Agent: groups, de-duplicates and explains findings; builds JSON, HTML and PDF reports
following the report specification (section 7)."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from common.config import get_settings
from common.dedupe import merge_findings
from common.evidence import TEXT_FIELDS, redact_text_fields, secret_values
from common.models import (
    SEVERITY_ORDER,
    Category,
    Defect,
    Finding,
    RejectedFinding,
    ReportValidationResult,
    ScanStats,
    Severity,
    SuppressedFinding,
    utcnow,
)
from common.severity import CWE_CATALOG, CWE_RE, OWASP_RE, is_blocking, owasp_for

TEMPLATES = Path(__file__).resolve().parent / "templates"
SEV_WEIGHT = {"critical": 10, "major": 5, "minor": 2, "info": 0.5}
RISK = [("critical", "Critical"), ("major", "High"), ("minor", "Medium"), ("info", "Low")]
SECRET_LITERAL = re.compile(r"""(['"])([^'"]{2})([^'"]{2,})\1""")
LIMITATIONS = [
    "Static analysis combined with LLM reasoning; no dynamic testing (DAST) or penetration testing was performed.",
    "Primary language is Python; other languages receive secret and dependency scanning only.",
    "Findings are limited to the files and size limits listed in Scope and method.",
    "LLM explanations are validated for evidence, but human review is still required before acting on them.",
]


def mask_secret_evidence(evidence: str) -> str:
    def repl(m: re.Match) -> str:
        return f"{m.group(1)}{m.group(2)}{'*' * max(4, len(m.group(3)))}{m.group(1)}"

    return SECRET_LITERAL.sub(repl, evidence) if "***" not in evidence else evidence


class ReportGenerator:
    def __init__(self) -> None:
        self.env = Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=select_autoescape(["html", "j2"]))

    # ------------------------------------------------------------------ build
    def build(self, *, scan: dict, findings: list[Finding], suppressed: list[SuppressedFinding] | None = None,
              rejected: list[RejectedFinding] | None = None, fixed: list[dict] | None = None,
              stats: ScanStats | None = None, knowledge_sources: list[str] | None = None) -> dict:
        s = get_settings()
        items = merge_findings([f.model_copy(deep=True) for f in findings])
        items.sort(key=lambda f: f.sort_key())
        secrets = set().union(*[secret_values(getattr(f, k) or "") for f in items for k in TEXT_FIELDS], set())
        for f in items:  # extra raw values from secret findings (e.g. a bare literal in the evidence)
            if f.concept == "hardcoded-secret":
                secrets |= {m.group(2) + m.group(3) for m in SECRET_LITERAL.finditer(f.evidence)}
        for i, f in enumerate(items, 1):
            f.id = f"CG-{i:04d}"
            if f.concept == "hardcoded-secret":
                f.evidence = mask_secret_evidence(f.evidence)
            for k, v in redact_text_fields(f.model_dump(include=set(TEXT_FIELDS)), secrets).items():
                setattr(f, k, v)
            if f.cwe and not f.owasp:
                f.owasp = owasp_for(f.cwe)
        stats = stats or ScanStats()
        report = {
            "schema_version": "1.0",
            "scan": {**scan, "generated_at": utcnow()},
            "scope": {
                "files_total": stats.files_total, "files_scanned": stats.files_scanned,
                "files_skipped": stats.files_skipped, "llm_reviewed_files": stats.llm_files,
                "tools": stats.tools, "tool_calls": stats.tool_calls, "llm_calls": stats.llm_calls,
                "hallucinations_dropped": stats.hallucinations_dropped, "partial": stats.partial,
                "injection_markers": stats.injection_markers, "duration_s": stats.duration_s,
                "knowledge_sources": knowledge_sources or [],
                "limits": {"MAX_FILES": s.max_files, "MAX_TOKENS_PER_FILE": s.max_tokens_per_file,
                           "MAX_LLM_FILES": s.max_llm_files, "MAX_TOOL_CALLS": s.max_tool_calls,
                           "SCAN_TIMEOUT_SECONDS": s.scan_timeout_seconds,
                           "MAX_TOKENS_PER_SCAN": s.max_tokens_per_scan, "MAX_FILE_KB": s.max_file_kb},
            },
            "findings": [f.model_dump(mode="json") for f in items],
            "suppressed": [{**x.model_dump(mode="json", exclude={"finding"}),
                            "finding": x.finding.model_dump(mode="json")} for x in (suppressed or [])],
            "fixed": fixed or [],
            "rejected_count": len(rejected or []),
            "rejected": [{"title": r.finding.title, "file_path": r.finding.file_path, "line": r.finding.start_line,
                          "tools": r.finding.tools, "reason": r.reason} for r in (rejected or [])],
            "removed_by_validation": [],
            "validation": None,
            "appendix": {"limitations": LIMITATIONS,
                         "config": {"prompt_version": s.prompt_version, "rag_enabled": s.use_rag,
                                    "rag_top_k": s.rag_top_k, "use_mocks": s.use_mocks}},
        }
        self.recompute(report)
        return report

    def recompute(self, report: dict) -> None:
        """(Re)derive every summary section from the detailed findings so counts always match."""
        items = [Finding.model_validate(f) for f in report["findings"]]
        by_sev = Counter(f.severity.value for f in items)
        by_cat = Counter(f.category.value for f in items)
        blocking = [f for f in items if is_blocking(f.category, f.severity)]
        risk = next((label for sev, label in RISK if by_sev.get(sev)), "None")
        file_score: dict[str, list] = {}
        for f in items:
            sc = file_score.setdefault(f.file_path, [0.0, 0])
            sc[0] += SEV_WEIGHT[f.severity.value]
            sc[1] += 1
        report["summary"] = {
            "total": len(items),
            "by_severity": {s.value: by_sev.get(s.value, 0) for s in Severity},
            "by_category": {c.value: by_cat.get(c.value, 0) for c in Category},
            "risk_rating": risk,
            "blocking": len(blocking),
            "new": sum(1 for f in items if f.status == "new"),
            "existing": sum(1 for f in items if f.status == "existing"),
            "fixed": len(report.get("fixed", [])),
            "suppressed": len(report.get("suppressed", [])),
        }
        report["top_risky_files"] = [{"file": k, "score": round(v[0], 1), "findings": v[1]} for k, v in
                                     sorted(file_score.items(), key=lambda kv: (-kv[1][0], kv[0]))[:5]]
        report["dependencies"] = [f.id for f in items if f.concept == "vulnerable-dependency"]
        report["secrets"] = [f.id for f in items if f.concept == "hardcoded-secret"]
        smells = [f for f in items if f.category == Category.CODE_SMELL]
        report["code_quality"] = {"smells": [f.id for f in smells],
                                  "by_concept": dict(Counter(f.concept or "other" for f in smells)),
                                  "files_with_smells": len({f.file_path for f in smells})}
        report["recommendations"] = {
            "fix_first": [f.id for f in items if f.severity == Severity.CRITICAL],
            "fix_next": [f.id for f in items if f.severity == Severity.MAJOR],
            "backlog": [f.id for f in items if f.severity in (Severity.MINOR, Severity.INFO)],
        }

    # ------------------------------------------------------------------ corrections requested by the validator
    def apply_defects(self, report: dict, defects: list[Defect]) -> dict:
        drop_codes = {"path_not_found", "line_out_of_range", "evidence_mismatch", "duplicate"}
        drop = {d.finding_id for d in defects if d.code in drop_codes and d.finding_id}
        kept = []
        for f in report["findings"]:
            if f["id"] in drop:
                report["removed_by_validation"].append({"id": f["id"], "title": f["title"], "file_path": f["file_path"],
                                                        "reason": next(d.message for d in defects if d.finding_id == f["id"])})
                continue
            for d in defects:
                if d.finding_id != f["id"]:
                    continue
                if d.code == "bad_cwe":
                    f["cwe"] = None if not f.get("cwe") or not CWE_RE.match(f["cwe"]) or f["cwe"] not in CWE_CATALOG else f["cwe"]
                    f["owasp"] = owasp_for(f["cwe"])
                elif d.code == "bad_owasp":
                    f["owasp"] = owasp_for(f.get("cwe")) if f.get("owasp") and not OWASP_RE.match(f["owasp"]) else f.get("owasp")
                elif d.code == "missing_field":
                    f["explanation"] = f.get("explanation") or f"{f['title']} detected by {', '.join(f.get('tools', []))}."
                    f["suggested_fix"] = f.get("suggested_fix") or "Review and remediate this issue."
                elif d.code == "inconsistent_severity" and f["category"] == "code_smell":
                    f["severity"] = "info"
                elif d.code == "unknown_citation":
                    known = set(report["scope"].get("knowledge_sources", []))
                    f["citations"] = [c for c in f.get("citations", []) if c.get("source") in known]
                elif d.code == "unmasked_secret":
                    f["evidence"] = mask_secret_evidence(f["evidence"])
                    vals = set().union(*[secret_values(f.get(k) if isinstance(f.get(k), str) else "") for k in TEXT_FIELDS])
                    redact_text_fields(f, vals)
            kept.append(f)
        # de-duplicate and renumber
        items = merge_findings([Finding.model_validate(f) for f in kept])
        items.sort(key=lambda x: x.sort_key())
        for i, f in enumerate(items, 1):
            f.id = f"CG-{i:04d}"
        report["findings"] = [f.model_dump(mode="json") for f in items]
        self.recompute(report)
        return report

    def attach_validation(self, report: dict, result: ReportValidationResult) -> dict:
        report["validation"] = result.model_dump(mode="json")
        return report

    # ------------------------------------------------------------------ renderers
    def render_html(self, report: dict) -> str:
        findings = sorted(report["findings"], key=lambda f: (SEVERITY_ORDER[Severity(f["severity"])], f["file_path"]))
        by_id = {f["id"]: f for f in findings}
        return self.env.get_template("report.html.j2").render(r=report, findings=findings, by_id=by_id)

    def render_pdf(self, report: dict) -> bytes:
        from services.report_agent.pdf import render_pdf

        return render_pdf(report)
