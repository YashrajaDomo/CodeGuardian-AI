"""Typed schema shared by every agent (section 4.2 of the project guide)."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class Category(str, Enum):
    VULNERABILITY = "vulnerability"
    BUG = "bug"
    CODE_SMELL = "code_smell"
    ERROR = "error"


class Severity(str, Enum):
    CRITICAL = "critical"
    MAJOR = "major"
    MINOR = "minor"
    INFO = "info"


SEVERITY_ORDER = {Severity.CRITICAL: 0, Severity.MAJOR: 1, Severity.MINOR: 2, Severity.INFO: 3}


class Citation(BaseModel):
    source: str
    title: str = ""
    url: str = ""


class Finding(BaseModel):
    # ---- fields required by the guide (section 4.2) ----
    id: str
    category: Category
    severity: Severity
    title: str
    file_path: str
    start_line: int
    end_line: int
    evidence: str = Field(description="Exact code snippet from the repo")
    explanation: str
    rule_id: str | None = None  # e.g. Semgrep or Bandit rule
    cwe: str | None = None  # e.g. CWE-89
    owasp: str | None = None  # e.g. A03:2021 Injection
    suggested_fix: str
    confidence: float = 0.0  # set by Code Validation Agent
    validated: bool = False
    # ---- extensions used by the pipeline ----
    tools: list[str] = Field(default_factory=list, description="Tools/agents that reported it")
    concept: str | None = Field(default=None, description="Normalised issue concept used for dedupe")
    citations: list[Citation] = Field(default_factory=list)
    fingerprint: str | None = None
    status: Literal["new", "existing", "fixed"] | None = None
    validation_note: str | None = None
    fix_example: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)

    def sort_key(self) -> tuple:
        return (SEVERITY_ORDER[self.severity], self.file_path, self.start_line)


class SuppressedFinding(BaseModel):
    finding: Finding
    decision: str
    reason: str = ""
    user: str = ""
    decided_at: str = ""


class RejectedFinding(BaseModel):
    finding: Finding
    reason: str


class ToolRun(BaseModel):
    tool: str
    available: bool = True
    findings: list[Finding] = Field(default_factory=list)
    error: str | None = None
    duration_s: float = 0.0


class ScanStats(BaseModel):
    files_total: int = 0
    files_scanned: int = 0
    files_skipped: list[str] = Field(default_factory=list)
    llm_files: list[str] = Field(default_factory=list)
    tool_calls: int = 0
    llm_calls: int = 0
    tools: dict[str, str] = Field(default_factory=dict)  # tool -> ok | unavailable | error
    hallucinations_dropped: int = 0
    injection_markers: list[str] = Field(default_factory=list)
    partial: bool = False
    duration_s: float = 0.0


class ScanResult(BaseModel):
    candidates: list[Finding]
    stats: ScanStats
    errors: list[str] = Field(default_factory=list)


class ValidationVerdict(BaseModel):
    """Structured output of the Code Validation Agent's LLM step."""

    is_real: bool = Field(description="True if the issue genuinely exists in the code")
    reachable: bool = Field(description="True if attacker/user-controlled data can reach it (or bug path is live)")
    mitigated: bool = Field(description="True if a mitigation is already present")
    final_severity: Severity
    confidence: float = Field(ge=0.0, le=1.0)
    justification: str


class ValidationResult(BaseModel):
    validated: list[Finding]
    rejected: list[RejectedFinding]
    suppressed: list[SuppressedFinding]


class LLMIssue(BaseModel):
    category: Category
    severity: Severity
    title: str
    start_line: int
    end_line: int
    evidence: str = Field(description="Exact code copied from the numbered listing (without line numbers)")
    explanation: str
    cwe: str | None = None
    suggested_fix: str


class Refinement(BaseModel):
    hint_id: str
    explanation: str
    suggested_fix: str
    fix_example: str | None = None


class FileReview(BaseModel):
    """Structured output of the Repo Scanner's LLM file review."""

    additional: list[LLMIssue] = Field(default_factory=list)
    refinements: list[Refinement] = Field(default_factory=list)


class JudgementIssue(BaseModel):
    finding_id: str
    problem: str


class ReportJudgement(BaseModel):
    """Structured output of the Report Validation Agent's LLM judgement step."""

    issues: list[JudgementIssue] = Field(default_factory=list)
    clarity_ok: bool = True


class Defect(BaseModel):
    code: str
    message: str
    finding_id: str | None = None


class CheckRecord(BaseModel):
    name: str
    passed: bool
    details: str = ""


class ReportValidationResult(BaseModel):
    status: Literal["approved", "defects"]
    defects: list[Defect] = Field(default_factory=list)
    warnings: list[Defect] = Field(default_factory=list)
    checks: list[CheckRecord] = Field(default_factory=list)
    validator: str = "local"
    validated_at: str = Field(default_factory=lambda: utcnow())


class FeedbackDecision(str, Enum):
    FALSE_POSITIVE = "false_positive"
    ACCEPTED_RISK = "accepted_risk"
    FIXED = "fixed"


class Feedback(BaseModel):
    repo: str
    fingerprint: str
    decision: FeedbackDecision
    reason: str = ""
    user: str
    finding_id: str | None = None
    rule_id: str | None = None
    file_path: str | None = None
    created_at: str = Field(default_factory=lambda: utcnow())


class ScanRequest(BaseModel):
    repo_url: str = Field(description="https://github.com/owner/repo or local:<folder> under LOCAL_REPOS_ROOT")
    ref: str | None = None
    mode: Literal["full", "pr"] = "full"


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
